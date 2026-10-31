# Stage ⑤: Jellyfin Server Management & Remote Control

Control and query the local/remote Jellyfin media server directly via its REST API.

## Configuration

In `jellyfin-arsenal/.env`:

```ini
# Jellyfin instance URL (default is http://localhost:8096)
JELLYFIN_URL=http://localhost:8096

# Jellyfin API Key with administrative privileges
JELLYFIN_API_KEY=65f1e543e6b14cbf9ead5485ab841db3
```

### How to get an API Key
If `JELLYFIN_API_KEY` is not set:
1. Open the Jellyfin Web UI (`http://localhost:8096` or `http://10.0.0.100:8096`).
2. Go to **Dashboard** (控制台) -> **Advanced** (高级) -> **API Keys** (API 密钥).
3. Click **+** to generate a key named `Antigravity` or `Meido`, copy it, and supply it to the assistant or add it to `.env`.

---

## Commands (`scripts/jellyfin.py`)

Run scripts from `skills/jellyfin-arsenal/scripts`:

### 1. Server Status
```powershell
uv run jellyfin.py info
```
Returns server name, version, host platform, and startup completion state.

### 2. List Libraries
```powershell
uv run jellyfin.py libraries
```
Lists all configured virtual media folders, collection types (`tvshows`, `movies`, `music`, `boxsets`), folder locations, and current scan status.

### 3. Trigger Library Refresh / Scan
```powershell
# Scan all libraries
uv run jellyfin.py scan

# Scan a specific library by name or item ID
uv run jellyfin.py scan -n "电影"
uv run jellyfin.py scan -n "动画"
```

### 4. Search Media Items
```powershell
uv run jellyfin.py search "<keyword>"
uv run jellyfin.py search "葬送的芙莉莲" --type Series
uv run jellyfin.py search "世界" --limit 10
```

### 5. Check Recently Added Items
```powershell
uv run jellyfin.py latest
uv run jellyfin.py latest -n "电影" --limit 5
```

### 6. Active Sessions & Playback Status
```powershell
uv run jellyfin.py sessions
```
Lists connected devices, current playback title, progress percentage, and paused/playing state.

### 7. Remote Playback Control
```powershell
# Actions: pause, resume, playpause, stop, next, prev
uv run jellyfin.py control <session_id> pause
uv run jellyfin.py control <session_id> resume
```

### 8. Send Notification to Client Screen
```powershell
uv run jellyfin.py message <session_id> "转码已完成，祝您观影愉快喵！" --header "Antigravity"
```
