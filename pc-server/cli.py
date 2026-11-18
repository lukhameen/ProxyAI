#!/usr/bin/env python3
"""
ProxyAI CLI - Command line interface for traffic analysis
"""

import argparse
import json
import sqlite3
from pathlib import Path
import sys

DB_PATH = Path(__file__).parent / "proxyai.db"

def get_db():
    if not DB_PATH.exists():
        print(f"Database not found at {DB_PATH}", file=sys.stderr)
        print("Start the server first to create the database.", file=sys.stderr)
        sys.exit(1)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn

def cmd_list(args):
    db = get_db()

    query = """
        SELECT r.id, r.timestamp, r.method, r.url, r.host, res.status_code
        FROM requests r
        LEFT JOIN responses res ON r.id = res.request_id
    """
    params = []

    conditions = []
    if args.host:
        conditions.append("r.host LIKE ?")
        params.append(f"%{args.host}%")
    if args.method:
        conditions.append("r.method = ?")
        params.append(args.method.upper())

    if conditions:
        query += " WHERE " + " AND ".join(conditions)

    query += " ORDER BY r.timestamp DESC LIMIT ?"
    params.append(args.limit)

    cursor = db.execute(query, params)
    rows = cursor.fetchall()

    if args.json:
        print(json.dumps([dict(r) for r in rows], indent=2))
    else:
        for row in rows:
            status = row['status_code'] or '-'
            print(f"{row['method']:6} {status:4} {row['url'][:80]}")

def cmd_show(args):
    db = get_db()

    cursor = db.execute("""
        SELECT r.*, res.status_code, res.status_message, res.headers as res_headers, res.body as res_body
        FROM requests r
        LEFT JOIN responses res ON r.id = res.request_id
        WHERE r.id LIKE ?
    """, (f"{args.id}%",))

    row = cursor.fetchone()
    if not row:
        print("Request not found", file=sys.stderr)
        sys.exit(1)

    print(f"\n{'='*60}")
    print(f"REQUEST: {row['method']} {row['url']}")
    print(f"{'='*60}")

    headers = json.loads(row['headers']) if row['headers'] else {}
    print("\nHeaders:")
    for k, v in headers.items():
        print(f"  {k}: {v}")

    if row['body']:
        print("\nBody:")
        body = row['body'].decode('utf-8', errors='replace') if isinstance(row['body'], bytes) else row['body']
        try:
            print(json.dumps(json.loads(body), indent=2))
        except:
            print(body)

    if row['status_code']:
        print(f"\n{'='*60}")
        print(f"RESPONSE: {row['status_code']} {row['status_message']}")
        print(f"{'='*60}")

        res_headers = json.loads(row['res_headers']) if row['res_headers'] else {}
        print("\nHeaders:")
        for k, v in res_headers.items():
            print(f"  {k}: {v}")

        if row['res_body']:
            print("\nBody:")
            body = row['res_body'].decode('utf-8', errors='replace') if isinstance(row['res_body'], bytes) else row['res_body']
            try:
                print(json.dumps(json.loads(body), indent=2))
            except:
                print(body[:2000] + "..." if len(body) > 2000 else body)

def cmd_search(args):
    db = get_db()

    cursor = db.execute("""
        SELECT r.id, r.method, r.url, res.status_code
        FROM requests r
        LEFT JOIN responses res ON r.id = res.request_id
        WHERE r.url LIKE ? OR r.headers LIKE ? OR r.body LIKE ?
        ORDER BY r.timestamp DESC
        LIMIT 50
    """, (f"%{args.query}%", f"%{args.query}%", f"%{args.query}%"))

    rows = cursor.fetchall()

    if args.json:
        print(json.dumps([dict(r) for r in rows], indent=2))
    else:
        for row in rows:
            status = row['status_code'] or '-'
            print(f"{row['id'][:8]} {row['method']:6} {status:4} {row['url'][:60]}")

def cmd_export(args):
    db = get_db()

    # HAR export
    cursor = db.execute("""
        SELECT r.*, res.status_code, res.status_message, res.headers as res_headers, res.body as res_body
        FROM requests r
        LEFT JOIN responses res ON r.id = res.request_id
        ORDER BY r.timestamp
    """)

    from datetime import datetime
    import base64

    entries = []
    for row in cursor.fetchall():
        entry = {
            "startedDateTime": datetime.fromtimestamp(row['timestamp'] / 1000).isoformat() + "Z",
            "request": {
                "method": row['method'],
                "url": row['url'],
                "headers": [{"name": k, "value": v} for k, v in json.loads(row['headers'] or '{}').items()]
            }
        }

        if row['body']:
            entry["request"]["postData"] = {
                "text": row['body'].decode('utf-8', errors='replace') if isinstance(row['body'], bytes) else row['body']
            }

        if row['status_code']:
            entry["response"] = {
                "status": row['status_code'],
                "statusText": row['status_message'],
                "headers": [{"name": k, "value": v} for k, v in json.loads(row['res_headers'] or '{}').items()]
            }
            if row['res_body']:
                entry["response"]["content"] = {
                    "text": base64.b64encode(row['res_body']).decode() if isinstance(row['res_body'], bytes) else row['res_body']
                }

        entries.append(entry)

    har = {
        "log": {
            "version": "1.2",
            "creator": {"name": "ProxyAI", "version": "1.0"},
            "entries": entries
        }
    }

    output = args.output or f"proxyai_export_{int(datetime.now().timestamp())}.har"
    with open(output, 'w') as f:
        json.dump(har, f, indent=2)
    print(f"Exported {len(entries)} requests to {output}")

def cmd_curl(args):
    db = get_db()

    cursor = db.execute("""
        SELECT method, url, headers, body
        FROM requests WHERE id LIKE ?
    """, (f"{args.id}%",))

    row = cursor.fetchone()
    if not row:
        print("Request not found", file=sys.stderr)
        sys.exit(1)

    headers = json.loads(row['headers']) if row['headers'] else {}

    cmd = f"curl -X {row['method']} '{row['url']}'"
    for k, v in headers.items():
        cmd += f" \\\n  -H '{k}: {v}'"

    if row['body']:
        body = row['body'].decode('utf-8', errors='replace') if isinstance(row['body'], bytes) else row['body']
        cmd += f" \\\n  -d '{body}'"

    print(cmd)

def cmd_clear(args):
    if not args.yes:
        confirm = input("Clear all captured requests? [y/N] ")
        if confirm.lower() != 'y':
            print("Cancelled")
            return

    db = get_db()
    db.execute("DELETE FROM responses")
    db.execute("DELETE FROM requests")
    db.commit()
    print("Cleared all requests")

def cmd_stats(args):
    db = get_db()

    cursor = db.execute("""
        SELECT COUNT(*) as total,
               COUNT(DISTINCT host) as hosts
        FROM requests
    """)
    row = cursor.fetchone()

    print(f"Total requests: {row['total']}")
    print(f"Unique hosts: {row['hosts']}")

    print("\nBy method:")
    for r in db.execute("SELECT method, COUNT(*) as c FROM requests GROUP BY method ORDER BY c DESC"):
        print(f"  {r['method']}: {r['c']}")

    print("\nTop hosts:")
    for r in db.execute("SELECT host, COUNT(*) as c FROM requests GROUP BY host ORDER BY c DESC LIMIT 10"):
        print(f"  {r['host']}: {r['c']}")

def main():
    parser = argparse.ArgumentParser(description="ProxyAI CLI")
    subparsers = parser.add_subparsers(dest='command', required=True)

    # list
    p_list = subparsers.add_parser('list', aliases=['ls'], help='List captured requests')
    p_list.add_argument('-l', '--limit', type=int, default=50)
    p_list.add_argument('-H', '--host', help='Filter by host')
    p_list.add_argument('-m', '--method', help='Filter by method')
    p_list.add_argument('--json', action='store_true')
    p_list.set_defaults(func=cmd_list)

    # show
    p_show = subparsers.add_parser('show', help='Show request details')
    p_show.add_argument('id', help='Request ID (prefix match)')
    p_show.set_defaults(func=cmd_show)

    # search
    p_search = subparsers.add_parser('search', help='Search requests')
    p_search.add_argument('query')
    p_search.add_argument('--json', action='store_true')
    p_search.set_defaults(func=cmd_search)

    # export
    p_export = subparsers.add_parser('export', help='Export to HAR')
    p_export.add_argument('-o', '--output', help='Output file')
    p_export.set_defaults(func=cmd_export)

    # curl
    p_curl = subparsers.add_parser('curl', help='Generate curl command')
    p_curl.add_argument('id', help='Request ID')
    p_curl.set_defaults(func=cmd_curl)

    # clear
    p_clear = subparsers.add_parser('clear', help='Clear all requests')
    p_clear.add_argument('-y', '--yes', action='store_true')
    p_clear.set_defaults(func=cmd_clear)

    # stats
    p_stats = subparsers.add_parser('stats', help='Show statistics')
    p_stats.set_defaults(func=cmd_stats)

    args = parser.parse_args()
    args.func(args)

if __name__ == "__main__":
    main()
