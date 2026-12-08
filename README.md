# ProxyAI

**Universal SSL-bypass proxy for Android with AI (MCP) integration**

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
![Android](https://img.shields.io/badge/Android-5.0%2B-3DDC84?logo=android&logoColor=white)
![Kotlin](https://img.shields.io/badge/Kotlin-7F52FF?logo=kotlin&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.8%2B-3776AB?logo=python&logoColor=white)
![MCP](https://img.shields.io/badge/MCP-Claude-D97757)

A free, open-source Android proxy app that captures all HTTP/HTTPS traffic with automatic SSL pinning bypass, streams to your PC, and integrates with AI assistants via MCP.

## Features

- **VPN-based Capture** - No root required, captures all app traffic
- **Universal SSL Bypass** - Automatically bypasses certificate pinning
- **Live PC Streaming** - Real-time traffic to your computer via WebSocket
- **AI/MCP Integration** - Claude and other AI can analyze traffic directly
- **Request Replay** - Replay captured requests
- **Multiple Export Formats** - HAR, JSON, cURL
- **Search & Filter** - Find specific requests quickly
- **Web UI** - View traffic in browser
- **CLI Tools** - Command line for automation
- **Offline Mode** - Capture without PC connection

## Architecture

```
┌─────────────────────┐         ┌─────────────────────┐         ┌─────────────────┐
│    Android App      │  WS/TCP │     PC Server       │   MCP   │   AI Assistant  │
│  ┌───────────────┐  │────────▶│  ┌───────────────┐  │────────▶│   (Claude)      │
│  │ VPN Service   │  │         │  │ WebSocket Srv │  │         │                 │
│  │ SSL Bypass    │  │         │  │ REST API      │  │         │  - Analyze      │
│  │ Traffic Store │  │         │  │ SQLite Store  │  │         │  - Find IDOR    │
│  │ Local UI      │  │         │  │ Web UI        │  │         │  - Find secrets │
│  └───────────────┘  │         │  │ MCP Server    │  │         │  - Export       │
└─────────────────────┘         └─────────────────────┘         └─────────────────┘
```

## Quick Start

### 1. Start PC Server
```bash
cd pc-server
pip install -r requirements.txt
python server.py --port 8765
```
Server will show:
- WebSocket: `ws://0.0.0.0:8765/traffic`
- REST API: `http://0.0.0.0:8765/api/`
- Web UI: `http://0.0.0.0:8765/ui`

### 2. Build Android App
Open the `android-app/` folder in **Android Studio**, let Gradle sync, then **Build → Build APK(s)**. Install it on your phone:
```bash
adb install android-app/app/build/outputs/apk/debug/app-debug.apk
```

### 3. Connect
1. Open ProxyAI app on Android
2. Enter your PC's IP address (find with `ifconfig` or `ip addr`)
3. Set port to 8765
4. Check "Stream to PC Server"
5. Tap "Start VPN"
6. Accept VPN permission
7. Browse any app - traffic appears on PC!

### 4. AI Integration (Claude)
Add to your Claude MCP config (`~/.claude/claude_desktop_config.json`):
```json
{
  "mcpServers": {
    "proxyai": {
      "command": "python3",
      "args": ["/path/to/ProxyAI/mcp-server/server.py"]
    }
  }
}
```

## Project Structure

```
ProxyAI/
├── android-app/              # Android VPN capture app
│   ├── app/src/main/
│   │   ├── java/com/proxyai/
│   │   │   ├── vpn/          # VPN service & packet handling
│   │   │   │   ├── ProxyVpnService.kt
│   │   │   │   └── PacketHandler.kt
│   │   │   ├── ssl/          # SSL bypass
│   │   │   │   └── SSLBypass.kt
│   │   │   ├── network/      # PC streaming
│   │   │   │   └── TrafficStreamer.kt
│   │   │   ├── storage/      # Local SQLite
│   │   │   │   └── RequestStorage.kt
│   │   │   └── ui/           # Activities
│   │   │       ├── MainActivity.kt
│   │   │       └── RequestDetailActivity.kt
│   │   └── res/              # Layouts
│   └── build.gradle
├── pc-server/                # Python PC server
│   ├── server.py             # Main WebSocket + REST server
│   ├── cli.py                # Command line tools
│   └── requirements.txt
├── mcp-server/               # MCP integration for AI
│   ├── server.py             # MCP server
│   ├── claude_config.json    # Example config
│   └── requirements.txt
├── .gitignore
└── README.md
```

## REST API

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/requests` | List captured requests |
| GET | `/api/requests/{id}` | Get request details |
| GET | `/api/search?q=` | Search requests |
| POST | `/api/replay/{id}` | Replay a request |
| DELETE | `/api/requests` | Clear all requests |
| GET | `/api/export/har` | Export as HAR |

## MCP Tools (for AI)

| Tool | Description |
|------|-------------|
| `list_requests` | List captured HTTP requests with filtering |
| `get_request` | Get full request/response details |
| `search_traffic` | Search by URL, host, headers, body |
| `find_sensitive_data` | Scan for tokens, passwords, keys, PII |
| `find_idor` | Find potential IDOR vulnerabilities |
| `analyze_auth` | Analyze authentication mechanisms |
| `find_api_endpoints` | Extract all API endpoints |
| `export_for_replay` | Export as curl/httpie commands |
| `compare_requests` | Compare two requests (session analysis) |
| `stats` | Traffic statistics |

## CLI Usage

```bash
# List requests
python cli.py list
python cli.py list --host api.example.com --method POST

# Show request details
python cli.py show abc123

# Search
python cli.py search "password"

# Generate curl command
python cli.py curl abc123

# Export to HAR
python cli.py export -o traffic.har

# Statistics
python cli.py stats

# Clear all
python cli.py clear -y
```

## SSL Bypass Methods

ProxyAI uses multiple techniques to bypass SSL pinning:

1. **TrustAllCerts** - Custom X509TrustManager that trusts all certificates
2. **HostnameVerifier** - Accepts all hostnames
3. **Network Security Config** - Trust user-installed certificates
4. **VPN Interception** - Capture at network layer

## Use Cases

### Pentesting Mobile Apps
1. Capture app traffic
2. Use MCP to ask Claude: "Find IDOR vulnerabilities"
3. Claude analyzes and reports potential issues
4. Replay modified requests to test

### API Discovery
```
Claude: "What API endpoints does this app use?"
MCP: find_api_endpoints()
Result: Grouped list of all endpoints
```

### Credential Hunting
```
Claude: "Find any hardcoded tokens or credentials"
MCP: find_sensitive_data(types=["tokens", "passwords", "keys"])
Result: List of found secrets with context
```

## Requirements

### Android
- Android 5.0+ (API 21+)
- VPN permission

### PC Server
- Python 3.8+
- aiohttp

### MCP Server
- Python 3.8+
- mcp package

## ⚠️ Legal & Responsible Use

ProxyAI is built for **security research, authorised penetration testing, and debugging your own apps**.
Only intercept traffic from devices and apps you own or have explicit written permission to test.
You are responsible for complying with all applicable laws. The authors accept no liability for misuse.

## Contributing

Pull requests are welcome! For big changes, please open an issue first to discuss what you would like to change.

1. Fork the repo
2. Create a branch: `git checkout -b feature/my-feature`
3. Commit your changes and open a pull request

## License

Released under the [MIT License](LICENSE) — free for personal and commercial use.

---

Built by [@mrhealer78](https://github.com/mrhealer78) for the security research community.
