#!/usr/bin/env python3
"""
ProxyAI PC Server
WebSocket server that receives traffic from Android app and provides REST API + MCP integration
"""

import asyncio
import json
import sqlite3
import base64
from datetime import datetime
from pathlib import Path
from typing import Optional
import argparse

from aiohttp import web
import aiohttp

DB_PATH = Path(__file__).parent / "proxyai.db"

class Database:
    def __init__(self, path: Path = DB_PATH):
        self.path = path
        self.conn = sqlite3.connect(str(path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self):
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS requests (
                id TEXT PRIMARY KEY,
                timestamp INTEGER,
                method TEXT,
                url TEXT,
                host TEXT,
                path TEXT,
                headers TEXT,
                body BLOB,
                is_https INTEGER
            );

            CREATE TABLE IF NOT EXISTS responses (
                request_id TEXT PRIMARY KEY,
                timestamp INTEGER,
                status_code INTEGER,
                status_message TEXT,
                headers TEXT,
                body BLOB,
                FOREIGN KEY (request_id) REFERENCES requests(id)
            );

            CREATE INDEX IF NOT EXISTS idx_requests_timestamp ON requests(timestamp);
            CREATE INDEX IF NOT EXISTS idx_requests_host ON requests(host);
        """)
        self.conn.commit()

    def save_request(self, data: dict):
        self.conn.execute("""
            INSERT OR REPLACE INTO requests
            (id, timestamp, method, url, host, path, headers, body, is_https)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            data['id'],
            data['timestamp'],
            data['method'],
            data['url'],
            data['host'],
            data['path'],
            json.dumps(data['headers']),
            base64.b64decode(data['body']) if data.get('body') else None,
            1 if data.get('isHttps') else 0
        ))
        self.conn.commit()

    def save_response(self, data: dict):
        self.conn.execute("""
            INSERT OR REPLACE INTO responses
            (request_id, timestamp, status_code, status_message, headers, body)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            data['requestId'],
            data['timestamp'],
            data['statusCode'],
            data['statusMessage'],
            json.dumps(data['headers']),
            base64.b64decode(data['body']) if data.get('body') else None
        ))
        self.conn.commit()

    def get_requests(self, limit: int = 100, offset: int = 0, host: str = None, method: str = None) -> list:
        query = """
            SELECT r.*, res.status_code, res.status_message
            FROM requests r
            LEFT JOIN responses res ON r.id = res.request_id
        """
        params = []

        conditions = []
        if host:
            conditions.append("r.host LIKE ?")
            params.append(f"%{host}%")
        if method:
            conditions.append("r.method = ?")
            params.append(method)

        if conditions:
            query += " WHERE " + " AND ".join(conditions)

        query += " ORDER BY r.timestamp DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        cursor = self.conn.execute(query, params)
        return [dict(row) for row in cursor.fetchall()]

    def get_request(self, request_id: str) -> Optional[dict]:
        cursor = self.conn.execute("""
            SELECT r.*, res.timestamp as res_timestamp, res.status_code, res.status_message,
                   res.headers as res_headers, res.body as res_body
            FROM requests r
            LEFT JOIN responses res ON r.id = res.request_id
            WHERE r.id = ?
        """, (request_id,))
        row = cursor.fetchone()
        return dict(row) if row else None

    def search(self, query: str) -> list:
        cursor = self.conn.execute("""
            SELECT r.*, res.status_code, res.status_message
            FROM requests r
            LEFT JOIN responses res ON r.id = res.request_id
            WHERE r.url LIKE ? OR r.host LIKE ? OR r.headers LIKE ?
            ORDER BY r.timestamp DESC
            LIMIT 100
        """, (f"%{query}%", f"%{query}%", f"%{query}%"))
        return [dict(row) for row in cursor.fetchall()]

    def clear(self):
        self.conn.execute("DELETE FROM responses")
        self.conn.execute("DELETE FROM requests")
        self.conn.commit()

    def export_har(self) -> dict:
        requests = self.get_requests(limit=10000)
        entries = []

        for req in requests:
            details = self.get_request(req['id'])
            if not details:
                continue

            entry = {
                "startedDateTime": datetime.fromtimestamp(details['timestamp'] / 1000).isoformat() + "Z",
                "request": {
                    "method": details['method'],
                    "url": details['url'],
                    "headers": [{"name": k, "value": v} for k, v in json.loads(details['headers']).items()],
                }
            }

            if details.get('body'):
                entry["request"]["postData"] = {
                    "text": details['body'].decode('utf-8', errors='replace') if isinstance(details['body'], bytes) else details['body']
                }

            if details.get('status_code'):
                entry["response"] = {
                    "status": details['status_code'],
                    "statusText": details['status_message'],
                    "headers": [{"name": k, "value": v} for k, v in json.loads(details['res_headers'] or '{}').items()],
                }
                if details.get('res_body'):
                    body = details['res_body']
                    entry["response"]["content"] = {
                        "text": base64.b64encode(body).decode() if isinstance(body, bytes) else body
                    }

            entries.append(entry)

        return {
            "log": {
                "version": "1.2",
                "creator": {"name": "ProxyAI", "version": "1.0"},
                "entries": entries
            }
        }


class ProxyAIServer:
    def __init__(self, host: str = "0.0.0.0", port: int = 8765):
        self.host = host
        self.port = port
        self.db = Database()
        self.websockets = set()
        self.app = web.Application()
        self._setup_routes()

    def _setup_routes(self):
        self.app.router.add_get('/traffic', self.websocket_handler)
        self.app.router.add_get('/api/requests', self.api_get_requests)
        self.app.router.add_get('/api/requests/{id}', self.api_get_request)
        self.app.router.add_get('/api/search', self.api_search)
        self.app.router.add_post('/api/replay/{id}', self.api_replay)
        self.app.router.add_delete('/api/requests', self.api_clear)
        self.app.router.add_get('/api/export/har', self.api_export_har)
        self.app.router.add_get('/', self.index_handler)
        self.app.router.add_get('/ui', self.ui_handler)

    async def websocket_handler(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)

        self.websockets.add(ws)
        print(f"[+] Android device connected. Total: {len(self.websockets)}")

        try:
            async for msg in ws:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    await self.handle_message(msg.data)
                elif msg.type == aiohttp.WSMsgType.ERROR:
                    print(f"[-] WebSocket error: {ws.exception()}")
        finally:
            self.websockets.discard(ws)
            print(f"[-] Android device disconnected. Total: {len(self.websockets)}")

        return ws

    async def handle_message(self, data: str):
        try:
            message = json.loads(data)
            msg_type = message.get('type')

            if msg_type == 'request':
                req_data = message['data']
                self.db.save_request(req_data)
                print(f"[REQ] {req_data['method']} {req_data['url']}")

            elif msg_type == 'response':
                res_data = message['data']
                self.db.save_response(res_data)
                print(f"[RES] {res_data['statusCode']} for {res_data['requestId'][:8]}...")

            elif msg_type == 'pong':
                pass

        except Exception as e:
            print(f"[!] Error handling message: {e}")

    async def api_get_requests(self, request):
        limit = int(request.query.get('limit', 100))
        offset = int(request.query.get('offset', 0))
        host = request.query.get('host')
        method = request.query.get('method')

        requests = self.db.get_requests(limit, offset, host, method)

        # Clean up binary data for JSON
        for req in requests:
            if req.get('body') and isinstance(req['body'], bytes):
                req['body'] = base64.b64encode(req['body']).decode()

        return web.json_response(requests)

    async def api_get_request(self, request):
        request_id = request.match_info['id']
        req = self.db.get_request(request_id)

        if not req:
            return web.json_response({"error": "Not found"}, status=404)

        # Clean up binary data
        if req.get('body') and isinstance(req['body'], bytes):
            req['body'] = base64.b64encode(req['body']).decode()
        if req.get('res_body') and isinstance(req['res_body'], bytes):
            req['res_body'] = base64.b64encode(req['res_body']).decode()

        return web.json_response(req)

    async def api_search(self, request):
        query = request.query.get('q', '')
        results = self.db.search(query)

        for req in results:
            if req.get('body') and isinstance(req['body'], bytes):
                req['body'] = base64.b64encode(req['body']).decode()

        return web.json_response(results)

    async def api_replay(self, request):
        request_id = request.match_info['id']
        req = self.db.get_request(request_id)

        if not req:
            return web.json_response({"error": "Not found"}, status=404)

        # Replay request
        headers = json.loads(req['headers'])
        body = req['body']

        async with aiohttp.ClientSession() as session:
            try:
                async with session.request(
                    method=req['method'],
                    url=req['url'],
                    headers=headers,
                    data=body,
                    ssl=False
                ) as response:
                    resp_body = await response.read()
                    return web.json_response({
                        "status": response.status,
                        "headers": dict(response.headers),
                        "body": base64.b64encode(resp_body).decode()
                    })
            except Exception as e:
                return web.json_response({"error": str(e)}, status=500)

    async def api_clear(self, request):
        self.db.clear()
        return web.json_response({"status": "cleared"})

    async def api_export_har(self, request):
        har = self.db.export_har()
        return web.json_response(har)

    async def index_handler(self, request):
        return web.Response(text="""
ProxyAI Server Running

API Endpoints:
  GET  /api/requests         - List captured requests
  GET  /api/requests/{id}    - Get request details
  GET  /api/search?q=        - Search requests
  POST /api/replay/{id}      - Replay a request
  DELETE /api/requests       - Clear all requests
  GET  /api/export/har       - Export as HAR

WebSocket:
  ws://host:port/traffic     - Connect Android app here

Web UI:
  /ui                        - View requests in browser
        """, content_type='text/plain')

    async def ui_handler(self, request):
        return web.Response(text=WEB_UI_HTML, content_type='text/html')

    def run(self):
        print(f"""
╔══════════════════════════════════════════════════════════════╗
║                     ProxyAI Server                           ║
╠══════════════════════════════════════════════════════════════╣
║  WebSocket: ws://{self.host}:{self.port}/traffic                       ║
║  REST API:  http://{self.host}:{self.port}/api/                        ║
║  Web UI:    http://{self.host}:{self.port}/ui                          ║
╚══════════════════════════════════════════════════════════════╝
        """)
        web.run_app(self.app, host=self.host, port=self.port, print=None)


WEB_UI_HTML = """
<!DOCTYPE html>
<html>
<head>
    <title>ProxyAI - Traffic Viewer</title>
    <style>
        * { box-sizing: border-box; margin: 0; padding: 0; }
        body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, monospace; background: #121212; color: #fff; }
        .header { background: #1e1e1e; padding: 16px; border-bottom: 1px solid #333; display: flex; justify-content: space-between; align-items: center; }
        .header h1 { font-size: 24px; color: #4CAF50; }
        .controls { display: flex; gap: 8px; }
        .btn { padding: 8px 16px; border: none; border-radius: 4px; cursor: pointer; font-size: 14px; }
        .btn-primary { background: #4CAF50; color: white; }
        .btn-danger { background: #FF5722; color: white; }
        .btn-secondary { background: #2196F3; color: white; }
        .container { display: flex; height: calc(100vh - 60px); }
        .request-list { width: 50%; border-right: 1px solid #333; overflow-y: auto; }
        .request-detail { width: 50%; overflow-y: auto; padding: 16px; }
        .request-item { padding: 12px 16px; border-bottom: 1px solid #252525; cursor: pointer; display: flex; align-items: center; gap: 12px; }
        .request-item:hover { background: #252525; }
        .request-item.selected { background: #333; }
        .method { padding: 4px 8px; border-radius: 4px; font-size: 12px; font-weight: bold; min-width: 60px; text-align: center; }
        .method-GET { background: #4CAF50; }
        .method-POST { background: #2196F3; }
        .method-PUT { background: #FFC107; color: #000; }
        .method-DELETE { background: #FF5722; }
        .method-PATCH { background: #9C27B0; }
        .url { flex: 1; color: #aaa; font-size: 13px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .status { font-size: 12px; font-weight: bold; }
        .status-2xx { color: #4CAF50; }
        .status-3xx { color: #FFC107; }
        .status-4xx { color: #FF5722; }
        .status-5xx { color: #f44336; }
        .time { color: #666; font-size: 11px; }
        .section { margin-bottom: 16px; }
        .section-title { color: #4CAF50; font-size: 14px; font-weight: bold; margin-bottom: 8px; }
        .code-block { background: #1e1e1e; padding: 12px; border-radius: 4px; font-size: 12px; white-space: pre-wrap; word-break: break-all; max-height: 300px; overflow-y: auto; }
        .search { padding: 8px; background: #1e1e1e; border-bottom: 1px solid #333; }
        .search input { width: 100%; padding: 8px 12px; background: #252525; border: 1px solid #333; border-radius: 4px; color: #fff; font-size: 14px; }
        .empty { text-align: center; padding: 40px; color: #666; }
    </style>
</head>
<body>
    <div class="header">
        <h1>ProxyAI</h1>
        <div class="controls">
            <button class="btn btn-primary" onclick="refresh()">Refresh</button>
            <button class="btn btn-secondary" onclick="exportHar()">Export HAR</button>
            <button class="btn btn-danger" onclick="clearAll()">Clear All</button>
        </div>
    </div>
    <div class="container">
        <div class="request-list">
            <div class="search">
                <input type="text" id="search" placeholder="Search requests..." oninput="search(this.value)">
            </div>
            <div id="requests"></div>
        </div>
        <div class="request-detail" id="detail">
            <div class="empty">Select a request to view details</div>
        </div>
    </div>
    <script>
        let requests = [];
        let selectedId = null;

        async function refresh() {
            const res = await fetch('/api/requests?limit=500');
            requests = await res.json();
            renderList(requests);
        }

        async function search(q) {
            if (!q) { renderList(requests); return; }
            const res = await fetch('/api/search?q=' + encodeURIComponent(q));
            const results = await res.json();
            renderList(results);
        }

        function renderList(items) {
            const container = document.getElementById('requests');
            if (!items.length) {
                container.innerHTML = '<div class="empty">No requests captured</div>';
                return;
            }
            container.innerHTML = items.map(r => `
                <div class="request-item ${r.id === selectedId ? 'selected' : ''}" onclick="showDetail('${r.id}')">
                    <span class="method method-${r.method}">${r.method}</span>
                    <span class="url">${r.url}</span>
                    <span class="status status-${Math.floor((r.status_code || 0) / 100)}xx">${r.status_code || '-'}</span>
                    <span class="time">${new Date(r.timestamp).toLocaleTimeString()}</span>
                </div>
            `).join('');
        }

        async function showDetail(id) {
            selectedId = id;
            renderList(requests);

            const res = await fetch('/api/requests/' + id);
            const req = await res.json();

            const headers = JSON.parse(req.headers || '{}');
            const resHeaders = req.res_headers ? JSON.parse(req.res_headers) : {};

            let body = '';
            if (req.body) {
                try { body = atob(req.body); } catch { body = req.body; }
                try { body = JSON.stringify(JSON.parse(body), null, 2); } catch {}
            }

            let resBody = '';
            if (req.res_body) {
                try { resBody = atob(req.res_body); } catch { resBody = req.res_body; }
                try { resBody = JSON.stringify(JSON.parse(resBody), null, 2); } catch {}
            }

            document.getElementById('detail').innerHTML = `
                <div class="section">
                    <div class="section-title">REQUEST</div>
                    <div class="code-block">${req.method} ${req.url}</div>
                </div>
                <div class="section">
                    <div class="section-title">REQUEST HEADERS</div>
                    <div class="code-block">${Object.entries(headers).map(([k,v]) => k + ': ' + v).join('\\n') || '(none)'}</div>
                </div>
                <div class="section">
                    <div class="section-title">REQUEST BODY</div>
                    <div class="code-block">${body || '(empty)'}</div>
                </div>
                <div class="section">
                    <div class="section-title">RESPONSE ${req.status_code || ''} ${req.status_message || ''}</div>
                </div>
                <div class="section">
                    <div class="section-title">RESPONSE HEADERS</div>
                    <div class="code-block">${Object.entries(resHeaders).map(([k,v]) => k + ': ' + v).join('\\n') || '(none)'}</div>
                </div>
                <div class="section">
                    <div class="section-title">RESPONSE BODY</div>
                    <div class="code-block">${resBody || '(empty)'}</div>
                </div>
                <div class="controls" style="margin-top: 16px;">
                    <button class="btn btn-primary" onclick="replay('${id}')">Replay Request</button>
                </div>
            `;
        }

        async function replay(id) {
            const res = await fetch('/api/replay/' + id, { method: 'POST' });
            const data = await res.json();
            alert('Response: ' + data.status + '\\n' + (data.error || 'Success'));
        }

        async function exportHar() {
            const res = await fetch('/api/export/har');
            const har = await res.json();
            const blob = new Blob([JSON.stringify(har, null, 2)], { type: 'application/json' });
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = 'proxyai_export_' + Date.now() + '.har';
            a.click();
        }

        async function clearAll() {
            if (!confirm('Clear all captured requests?')) return;
            await fetch('/api/requests', { method: 'DELETE' });
            refresh();
            document.getElementById('detail').innerHTML = '<div class="empty">Select a request to view details</div>';
        }

        refresh();
        setInterval(refresh, 5000);
    </script>
</body>
</html>
"""

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="ProxyAI PC Server")
    parser.add_argument("--host", default="0.0.0.0", help="Host to bind to")
    parser.add_argument("--port", type=int, default=8765, help="Port to listen on")
    args = parser.parse_args()

    server = ProxyAIServer(host=args.host, port=args.port)
    server.run()
