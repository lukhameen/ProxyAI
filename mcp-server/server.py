#!/usr/bin/env python3
"""
ProxyAI MCP Server
Model Context Protocol server for AI agent integration with captured HTTP traffic
"""

import json
import sqlite3
import base64
import sys
from pathlib import Path
from typing import Any

# MCP imports
try:
    from mcp.server import Server
    from mcp.server.stdio import stdio_server
    from mcp.types import Tool, TextContent, Resource
except ImportError:
    print("Error: mcp package not installed. Run: pip install mcp", file=sys.stderr)
    sys.exit(1)

DB_PATH = Path(__file__).parent.parent / "pc-server" / "proxyai.db"

server = Server("proxyai")

def get_db():
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

@server.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="list_requests",
            description="List captured HTTP requests. Use for initial exploration of traffic.",
            inputSchema={
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "default": 50, "description": "Max requests to return"},
                    "offset": {"type": "integer", "default": 0},
                    "host": {"type": "string", "description": "Filter by host"},
                    "method": {"type": "string", "description": "Filter by HTTP method"}
                }
            }
        ),
        Tool(
            name="get_request",
            description="Get full details of a specific request including headers and body",
            inputSchema={
                "type": "object",
                "properties": {
                    "request_id": {"type": "string", "description": "The request ID"}
                },
                "required": ["request_id"]
            }
        ),
        Tool(
            name="search_traffic",
            description="Search captured traffic by URL, host, headers, or body content",
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query"}
                },
                "required": ["query"]
            }
        ),
        Tool(
            name="find_sensitive_data",
            description="Scan traffic for potential sensitive data: tokens, keys, passwords, PII",
            inputSchema={
                "type": "object",
                "properties": {
                    "types": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Types to scan: tokens, passwords, emails, phones, cards, keys"
                    }
                }
            }
        ),
        Tool(
            name="find_idor",
            description="Analyze traffic for potential IDOR vulnerabilities - looks for ID parameters that could be manipulated",
            inputSchema={
                "type": "object",
                "properties": {
                    "include_responses": {"type": "boolean", "default": False}
                }
            }
        ),
        Tool(
            name="analyze_auth",
            description="Analyze authentication mechanisms in captured traffic",
            inputSchema={"type": "object", "properties": {}}
        ),
        Tool(
            name="find_api_endpoints",
            description="Extract and categorize all unique API endpoints from traffic",
            inputSchema={
                "type": "object",
                "properties": {
                    "group_by": {"type": "string", "enum": ["host", "method", "path"]}
                }
            }
        ),
        Tool(
            name="export_for_replay",
            description="Export requests in a format suitable for replay/fuzzing",
            inputSchema={
                "type": "object",
                "properties": {
                    "request_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Request IDs to export"
                    },
                    "format": {"type": "string", "enum": ["curl", "httpie", "raw"], "default": "curl"}
                }
            }
        ),
        Tool(
            name="compare_requests",
            description="Compare two requests to find differences (useful for session analysis)",
            inputSchema={
                "type": "object",
                "properties": {
                    "request_id_1": {"type": "string"},
                    "request_id_2": {"type": "string"}
                },
                "required": ["request_id_1", "request_id_2"]
            }
        ),
        Tool(
            name="stats",
            description="Get statistics about captured traffic",
            inputSchema={"type": "object", "properties": {}}
        )
    ]

@server.call_tool()
async def call_tool(name: str, arguments: dict[str, Any]) -> list[TextContent]:
    db = get_db()

    if name == "list_requests":
        return await list_requests(db, arguments)
    elif name == "get_request":
        return await get_request(db, arguments)
    elif name == "search_traffic":
        return await search_traffic(db, arguments)
    elif name == "find_sensitive_data":
        return await find_sensitive_data(db, arguments)
    elif name == "find_idor":
        return await find_idor(db, arguments)
    elif name == "analyze_auth":
        return await analyze_auth(db, arguments)
    elif name == "find_api_endpoints":
        return await find_api_endpoints(db, arguments)
    elif name == "export_for_replay":
        return await export_for_replay(db, arguments)
    elif name == "compare_requests":
        return await compare_requests(db, arguments)
    elif name == "stats":
        return await get_stats(db, arguments)

    return [TextContent(type="text", text=f"Unknown tool: {name}")]

async def list_requests(db, args):
    limit = args.get('limit', 50)
    offset = args.get('offset', 0)
    host = args.get('host')
    method = args.get('method')

    query = """
        SELECT r.id, r.timestamp, r.method, r.url, r.host, r.path, r.is_https,
               res.status_code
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
        params.append(method.upper())

    if conditions:
        query += " WHERE " + " AND ".join(conditions)

    query += " ORDER BY r.timestamp DESC LIMIT ? OFFSET ?"
    params.extend([limit, offset])

    cursor = db.execute(query, params)
    rows = cursor.fetchall()

    result = []
    for row in rows:
        result.append({
            "id": row['id'],
            "method": row['method'],
            "url": row['url'],
            "host": row['host'],
            "status": row['status_code'],
            "https": bool(row['is_https'])
        })

    return [TextContent(type="text", text=json.dumps(result, indent=2))]

async def get_request(db, args):
    request_id = args['request_id']

    cursor = db.execute("""
        SELECT r.*, res.status_code, res.status_message, res.headers as res_headers, res.body as res_body
        FROM requests r
        LEFT JOIN responses res ON r.id = res.request_id
        WHERE r.id = ?
    """, (request_id,))

    row = cursor.fetchone()
    if not row:
        return [TextContent(type="text", text="Request not found")]

    result = {
        "request": {
            "method": row['method'],
            "url": row['url'],
            "host": row['host'],
            "path": row['path'],
            "headers": json.loads(row['headers']) if row['headers'] else {},
            "body": decode_body(row['body'])
        }
    }

    if row['status_code']:
        result["response"] = {
            "status": row['status_code'],
            "message": row['status_message'],
            "headers": json.loads(row['res_headers']) if row['res_headers'] else {},
            "body": decode_body(row['res_body'])
        }

    return [TextContent(type="text", text=json.dumps(result, indent=2))]

async def search_traffic(db, args):
    query = args['query']

    cursor = db.execute("""
        SELECT r.id, r.method, r.url, r.host, r.headers, r.body, res.status_code
        FROM requests r
        LEFT JOIN responses res ON r.id = res.request_id
        WHERE r.url LIKE ? OR r.host LIKE ? OR r.headers LIKE ? OR r.body LIKE ?
        ORDER BY r.timestamp DESC
        LIMIT 50
    """, (f"%{query}%", f"%{query}%", f"%{query}%", f"%{query}%"))

    rows = cursor.fetchall()

    result = []
    for row in rows:
        result.append({
            "id": row['id'],
            "method": row['method'],
            "url": row['url'],
            "status": row['status_code'],
            "match_context": find_match_context(row, query)
        })

    return [TextContent(type="text", text=json.dumps(result, indent=2))]

async def find_sensitive_data(db, args):
    import re

    types = args.get('types', ['tokens', 'passwords', 'emails', 'keys'])

    patterns = {
        'tokens': [
            (r'[Bb]earer\s+[A-Za-z0-9\-_]+\.?[A-Za-z0-9\-_]*\.?[A-Za-z0-9\-_]*', 'JWT/Bearer Token'),
            (r'[Aa]ccess[_-]?[Tt]oken["\s:=]+["\']?([A-Za-z0-9\-_]+)', 'Access Token'),
            (r'[Rr]efresh[_-]?[Tt]oken["\s:=]+["\']?([A-Za-z0-9\-_]+)', 'Refresh Token'),
        ],
        'passwords': [
            (r'[Pp]assword["\s:=]+["\']?([^\s"\'&]+)', 'Password'),
            (r'[Pp]wd["\s:=]+["\']?([^\s"\'&]+)', 'Password'),
            (r'[Ss]ecret["\s:=]+["\']?([^\s"\'&]+)', 'Secret'),
        ],
        'emails': [
            (r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}', 'Email'),
        ],
        'phones': [
            (r'\+?[0-9]{10,15}', 'Phone Number'),
        ],
        'cards': [
            (r'\b(?:4[0-9]{12}(?:[0-9]{3})?|5[1-5][0-9]{14})\b', 'Credit Card'),
        ],
        'keys': [
            (r'[Aa][Pp][Ii][_-]?[Kk][Ee][Yy]["\s:=]+["\']?([A-Za-z0-9\-_]+)', 'API Key'),
            (r'sk_live_[A-Za-z0-9]+', 'Stripe Secret Key'),
            (r'AKIA[A-Z0-9]{16}', 'AWS Access Key'),
        ]
    }

    cursor = db.execute("SELECT id, url, headers, body FROM requests")
    rows = cursor.fetchall()

    findings = []

    for row in rows:
        content = f"{row['url']} {row['headers'] or ''} {decode_body(row['body'])}"

        for type_name in types:
            if type_name in patterns:
                for pattern, desc in patterns[type_name]:
                    matches = re.findall(pattern, content)
                    for match in matches:
                        findings.append({
                            "request_id": row['id'],
                            "type": desc,
                            "value": match if isinstance(match, str) else match[0] if match else "",
                            "url": row['url']
                        })

    return [TextContent(type="text", text=json.dumps(findings, indent=2))]

async def find_idor(db, args):
    import re

    cursor = db.execute("""
        SELECT r.id, r.method, r.url, r.path, r.headers, r.body, res.body as res_body
        FROM requests r
        LEFT JOIN responses res ON r.id = res.request_id
    """)
    rows = cursor.fetchall()

    id_patterns = [
        (r'/(\d+)(?:/|$)', 'Numeric ID in path'),
        (r'[?&]id=(\d+)', 'ID query parameter'),
        (r'[?&]user_?id=(\d+)', 'User ID parameter'),
        (r'[?&]account_?id=(\d+)', 'Account ID parameter'),
        (r'[?&]order_?id=(\d+)', 'Order ID parameter'),
        (r'"id"\s*:\s*(\d+)', 'ID in JSON body'),
        (r'"user_?[Ii]d"\s*:\s*(\d+)', 'User ID in JSON'),
        (r'[?&]uuid=([a-f0-9-]{36})', 'UUID parameter'),
    ]

    findings = []

    for row in rows:
        url = row['url']
        body = decode_body(row['body'])

        for pattern, desc in id_patterns:
            matches = re.findall(pattern, url + (body or ''))
            for match in matches:
                finding = {
                    "request_id": row['id'],
                    "method": row['method'],
                    "url": url,
                    "pattern": desc,
                    "value": match,
                    "risk": "HIGH" if 'user' in desc.lower() else "MEDIUM"
                }

                if args.get('include_responses') and row['res_body']:
                    res_body = decode_body(row['res_body'])
                    if res_body:
                        finding["response_preview"] = res_body[:200]

                findings.append(finding)

    # Deduplicate by URL pattern
    seen = set()
    unique_findings = []
    for f in findings:
        key = (f['method'], f['pattern'], f['value'])
        if key not in seen:
            seen.add(key)
            unique_findings.append(f)

    return [TextContent(type="text", text=json.dumps(unique_findings, indent=2))]

async def analyze_auth(db, args):
    cursor = db.execute("SELECT id, url, headers FROM requests")
    rows = cursor.fetchall()

    auth_findings = {
        "bearer_tokens": [],
        "basic_auth": [],
        "api_keys": [],
        "cookies": [],
        "custom_headers": []
    }

    for row in rows:
        headers = json.loads(row['headers']) if row['headers'] else {}

        for key, value in headers.items():
            key_lower = key.lower()

            if key_lower == 'authorization':
                if value.lower().startswith('bearer'):
                    auth_findings["bearer_tokens"].append({
                        "request_id": row['id'],
                        "url": row['url'],
                        "token_preview": value[:50] + "..."
                    })
                elif value.lower().startswith('basic'):
                    auth_findings["basic_auth"].append({
                        "request_id": row['id'],
                        "url": row['url']
                    })

            elif 'api' in key_lower and 'key' in key_lower:
                auth_findings["api_keys"].append({
                    "request_id": row['id'],
                    "header": key,
                    "url": row['url']
                })

            elif key_lower == 'cookie':
                auth_findings["cookies"].append({
                    "request_id": row['id'],
                    "url": row['url'],
                    "cookies": [c.split('=')[0] for c in value.split(';')]
                })

            elif key_lower.startswith('x-') and ('token' in key_lower or 'auth' in key_lower):
                auth_findings["custom_headers"].append({
                    "request_id": row['id'],
                    "header": key,
                    "url": row['url']
                })

    return [TextContent(type="text", text=json.dumps(auth_findings, indent=2))]

async def find_api_endpoints(db, args):
    group_by = args.get('group_by', 'host')

    cursor = db.execute("""
        SELECT DISTINCT method, host, path, url
        FROM requests
        ORDER BY host, path
    """)
    rows = cursor.fetchall()

    endpoints = {}

    for row in rows:
        if group_by == 'host':
            key = row['host']
        elif group_by == 'method':
            key = row['method']
        else:
            key = row['path'].split('/')[1] if '/' in row['path'] else row['path']

        if key not in endpoints:
            endpoints[key] = []

        endpoints[key].append({
            "method": row['method'],
            "path": row['path'],
            "url": row['url']
        })

    return [TextContent(type="text", text=json.dumps(endpoints, indent=2))]

async def export_for_replay(db, args):
    request_ids = args['request_ids']
    format_type = args.get('format', 'curl')

    exports = []

    for req_id in request_ids:
        cursor = db.execute("""
            SELECT method, url, headers, body
            FROM requests WHERE id = ?
        """, (req_id,))
        row = cursor.fetchone()

        if not row:
            continue

        headers = json.loads(row['headers']) if row['headers'] else {}
        body = decode_body(row['body'])

        if format_type == 'curl':
            cmd = f"curl -X {row['method']} '{row['url']}'"
            for k, v in headers.items():
                cmd += f" -H '{k}: {v}'"
            if body:
                cmd += f" -d '{body}'"
            exports.append(cmd)

        elif format_type == 'httpie':
            cmd = f"http {row['method']} '{row['url']}'"
            for k, v in headers.items():
                cmd += f" '{k}:{v}'"
            if body:
                cmd += f" <<< '{body}'"
            exports.append(cmd)

        else:  # raw
            raw = f"{row['method']} {row['url']}\n"
            for k, v in headers.items():
                raw += f"{k}: {v}\n"
            raw += f"\n{body or ''}"
            exports.append(raw)

    return [TextContent(type="text", text="\n\n---\n\n".join(exports))]

async def compare_requests(db, args):
    id1, id2 = args['request_id_1'], args['request_id_2']

    cursor = db.execute("SELECT * FROM requests WHERE id IN (?, ?)", (id1, id2))
    rows = {row['id']: dict(row) for row in cursor.fetchall()}

    if len(rows) != 2:
        return [TextContent(type="text", text="One or both requests not found")]

    r1, r2 = rows[id1], rows[id2]

    diff = {
        "url_diff": r1['url'] != r2['url'],
        "method_diff": r1['method'] != r2['method'],
        "header_diff": [],
        "body_diff": r1['body'] != r2['body']
    }

    h1 = json.loads(r1['headers']) if r1['headers'] else {}
    h2 = json.loads(r2['headers']) if r2['headers'] else {}

    all_keys = set(h1.keys()) | set(h2.keys())
    for key in all_keys:
        v1, v2 = h1.get(key), h2.get(key)
        if v1 != v2:
            diff["header_diff"].append({
                "header": key,
                "request_1": v1,
                "request_2": v2
            })

    return [TextContent(type="text", text=json.dumps(diff, indent=2))]

async def get_stats(db, args):
    cursor = db.execute("""
        SELECT
            COUNT(*) as total_requests,
            COUNT(DISTINCT host) as unique_hosts,
            COUNT(DISTINCT method) as methods_used
        FROM requests
    """)
    row = cursor.fetchone()

    method_cursor = db.execute("""
        SELECT method, COUNT(*) as count
        FROM requests GROUP BY method
    """)
    methods = {r['method']: r['count'] for r in method_cursor.fetchall()}

    status_cursor = db.execute("""
        SELECT
            CASE
                WHEN status_code < 300 THEN '2xx'
                WHEN status_code < 400 THEN '3xx'
                WHEN status_code < 500 THEN '4xx'
                ELSE '5xx'
            END as status_group,
            COUNT(*) as count
        FROM responses GROUP BY status_group
    """)
    statuses = {r['status_group']: r['count'] for r in status_cursor.fetchall()}

    host_cursor = db.execute("""
        SELECT host, COUNT(*) as count
        FROM requests GROUP BY host ORDER BY count DESC LIMIT 10
    """)
    top_hosts = {r['host']: r['count'] for r in host_cursor.fetchall()}

    stats = {
        "total_requests": row['total_requests'],
        "unique_hosts": row['unique_hosts'],
        "methods": methods,
        "status_codes": statuses,
        "top_hosts": top_hosts
    }

    return [TextContent(type="text", text=json.dumps(stats, indent=2))]

def decode_body(body):
    if not body:
        return None
    if isinstance(body, bytes):
        try:
            return body.decode('utf-8')
        except:
            return base64.b64encode(body).decode()
    return body

def find_match_context(row, query):
    for field in ['url', 'headers', 'body']:
        content = row[field]
        if content:
            if isinstance(content, bytes):
                content = content.decode('utf-8', errors='replace')
            if query.lower() in content.lower():
                idx = content.lower().find(query.lower())
                start = max(0, idx - 20)
                end = min(len(content), idx + len(query) + 20)
                return f"...{content[start:end]}..."
    return None

async def main():
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())

if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
