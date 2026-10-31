"""
Configuration for Super Publisher Skill
Centralizes constants, selectors, URLs, and shared paths
"""

import os
import socket
import sys
from pathlib import Path

DATA_DIR_ENV_VAR = "SUPER_PUBLISHER_DATA_DIR"
CDP_URL_ENV_VARS = (
    "TOUTIAO_CDP_URL",
    "CDP_URL",
    "CHROME_CDP_URL",
    "AGENT_BROWSER_CDP",
)
LEGACY_CDP_URL = "http://localhost:9222"


def _candidate_user_data_dirs() -> list[Path]:
    """Chrome/Edge user-data directories that may hold DevToolsActivePort."""
    dirs: list[Path] = []
    custom = os.getenv("CHROME_USER_DATA_DIR", "").strip()
    if custom:
        dirs.append(Path(custom).expanduser())
    home = Path.home()
    if sys.platform == "win32":
        local = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local"))
        dirs.extend(
            [
                local / "Google" / "Chrome" / "User Data",
                local / "Microsoft" / "Edge" / "User Data",
            ]
        )
    elif sys.platform == "darwin":
        app = home / "Library" / "Application Support"
        dirs.extend([app / "Google" / "Chrome", app / "Microsoft Edge"])
    else:
        config = home / ".config"
        dirs.extend([config / "google-chrome", config / "chromium"])
    unique: list[Path] = []
    for d in dirs:
        if d not in unique:
            unique.append(d)
    return unique


def _read_devtools_active_port(user_data_dir: Path) -> tuple[int, str | None] | None:
    """Parse ``DevToolsActivePort`` in a user-data dir.

    Returns ``(port, ws_path)`` where ``ws_path`` is the secret browser
    WebSocket path (Chrome 136+), or ``None`` when the file is missing / stale.
    """
    port_file = Path(user_data_dir) / "DevToolsActivePort"
    try:
        lines = port_file.read_text(encoding="utf-8").splitlines()
        port = int(lines[0].strip())
        ws_path = lines[1].strip() if len(lines) > 1 else ""
    except OSError, ValueError, IndexError:
        return None
    if ws_path and not ws_path.startswith("/"):
        # Older Chrome wrote just the browser UUID.
        ws_path = f"/devtools/browser/{ws_path}"
    return port, (ws_path or None)


def _tcp_reachable(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _discover_cdp_url() -> str | None:
    """Discover the CDP endpoint from DevToolsActivePort.

    Chrome 136+ disables HTTP ``/json`` discovery and only exposes the secret
    browser WebSocket URL (line 2 of the file); older builds get the plain
    HTTP endpoint. Returns None when no live endpoint is found.
    """
    for data_dir in _candidate_user_data_dirs():
        parsed = _read_devtools_active_port(data_dir)
        if not parsed:
            continue
        port, ws_path = parsed
        if not _tcp_reachable("127.0.0.1", port):
            continue
        if ws_path:
            return f"ws://127.0.0.1:{port}{ws_path}"
        return f"http://127.0.0.1:{port}"
    return None


def resolve_cdp_url(value=None) -> str:
    """Resolve the CDP URL.

    Precedence: CLI argument > environment variables > default
    localhost:9222 (when reachable) > DevToolsActivePort discovery
    (dynamic port + secret browser ws path) > legacy localhost:9222.
    """
    raw = ""
    if value:
        raw = str(value).strip()
    else:
        for env_var in CDP_URL_ENV_VARS:
            val = os.getenv(env_var)
            if val and val.strip():
                raw = val.strip()
                break

    if not raw:
        # Default port 9222 takes priority over dynamic discovery.
        if _tcp_reachable("127.0.0.1", 9222):
            raw = LEGACY_CDP_URL
        else:
            raw = _discover_cdp_url() or LEGACY_CDP_URL

    # Normalize pure port numbers (e.g. "9222" -> "http://localhost:9222")
    if raw.isdigit():
        return f"http://localhost:{raw}"

    if not raw.startswith(("http://", "https://", "ws://", "wss://")):
        return f"http://{raw}"

    return raw


def resolve_data_dir(value=None, home=None) -> Path:
    """Resolve one agent-neutral data directory for all local installations."""
    home_dir = Path(home) if home is not None else Path.home()
    configured = value if value is not None else os.getenv(DATA_DIR_ENV_VAR)

    if configured:
        data_dir = Path(configured).expanduser()
        if not data_dir.is_absolute():
            data_dir = home_dir / data_dir
    else:
        data_dir = home_dir / ".super-publisher" / "toutiao-publisher"

    return data_dir


# Paths
DATA_DIR = resolve_data_dir()
BROWSER_STATE_DIR = DATA_DIR / "browser_state"
BROWSER_PROFILE_DIR = BROWSER_STATE_DIR / "browser_profile"
STATE_FILE = BROWSER_STATE_DIR / "state.json"
AUTH_INFO_FILE = DATA_DIR / "auth_info.json"

# URLs
LOGIN_URL = "https://mp.toutiao.com/auth/page/login"
# Neutral authenticated console page used for session probing.
# Do NOT use an editor page (e.g. ARTICLE_PUBLISH_URL) for probing: it opens a
# "new article" editor tab every time authentication is verified.
PROFILE_URL = "https://mp.toutiao.com/profile_v4/index"
ARTICLE_PUBLISH_URL = "https://mp.toutiao.com/profile_v4/graphic/publish"
WEITOUTIAO_PUBLISH_URL = "https://mp.toutiao.com/profile_v4/weitoutiao/publish"
