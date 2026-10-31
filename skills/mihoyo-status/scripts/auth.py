"""CDP browser login and session management for miHoYo / Miyoushe accounts.

By default `login` connects to an **already-running** CDP-capable browser (e.g.
Chrome with remote debugging enabled in its settings), opens the miyoushe
login page in a new tab, waits for the user to log in, then captures the full
cookie set (including HttpOnly cookies) via the Chrome DevTools Protocol
`Network.getAllCookies` call and persists it for the check-in / daily-note
clients. Only when `--launch` is passed does it start a fresh dedicated browser
instance.

The CDP endpoint is discovered from the ``DevToolsActivePort`` file Chrome
writes into its user-data directory: line 1 is the dynamic port; line 2 (Chrome
136+) is the secret browser WebSocket path (HTTP ``/json`` discovery is
disabled on such builds, so the file is the only way in). Explicit
``MYS_CDP_PORT`` / ``CDP_PORT`` env, ``--port``, and a legacy scan around 9222
remain supported as fallbacks.

The captured session is the most complete cookie set available locally (vs. the
Starward database or browser profiles), which is what the risk-control
mitigation relies on: stuid/ltoken/stoken/cookie_token/mid + the *_v2 variants.
"""

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Self

from scripts.config import CONFIG_DIR, CONFIG_FILE, MYS_APP_VERSION, MYS_USER_AGENT
from scripts.cookie_extractor import CookieExtractor
from scripts.ego_browser import EgoError, ego_available, run_ego_script

LOGIN_URL = "https://www.miyoushe.com"
# All miHoYo/miyoushe authentication cookies we care about (session + uid + account).
AUTH_COOKIE_KEYS = {
    "stoken",
    "stoken_v2",
    "stuid",
    "login_uid",
    "ltoken",
    "ltoken_v2",
    "ltuid",
    "ltuid_v2",
    "cookie_token",
    "cookie_token_v2",
    "account_id",
    "account_id_v2",
    "account_mid_v2",
    "mid",
    "login_ticket",
}
COOKIE_DOMAINS = ("mihoyo.com", "miyoushe.com", "hoyolab.com", "hoyoverse.com")

DEFAULT_CDP_HOST = "127.0.0.1"
DEFAULT_CDP_PORT = 9222
CDP_SCAN_RANGE = 10  # legacy fallback ports 9222..9222+CDP_SCAN_RANGE-1
# How long to wait for a freshly launched browser to publish DevToolsActivePort.
LAUNCH_READY_TIMEOUT_SEC = 30
# The handshake may block while Chrome shows its remote-debugging permission
# prompt (Chrome 136+); this must be long enough for the user to click "Allow".
CDP_CONNECT_TIMEOUT_SEC = 60
# Short handshake budget used while scanning candidate ports.
CDP_PROBE_TIMEOUT_SEC = 3

# Known browser executables, in preference order.
BROWSER_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


def find_browser() -> str | None:
    """Return the first existing Chrome/Edge executable path."""
    for candidate in BROWSER_CANDIDATES:
        if os.path.exists(candidate):
            return candidate
    # Fall back to `where`-style lookup via PATH (e.g. portable installs).
    for name in ("chrome", "msedge"):
        found = shutil.which(name)
        if found:
            return found
    return None


def find_free_port() -> int:
    """Return an available TCP port for the CDP debugging endpoint."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ── DevToolsActivePort discovery ────────────────────────────────────────────


@dataclass
class CdpEndpoint:
    """A reachable Chrome DevTools endpoint.

    ``ws_path`` is the secret browser WebSocket path from
    ``DevToolsActivePort`` (Chrome 136+). When ``None`` the endpoint is a
    legacy Chrome reachable through the HTTP ``/json`` discovery endpoints.
    """

    host: str
    port: int
    ws_path: str | None = None

    @property
    def http_base(self) -> str:
        return f"http://{self.host}:{self.port}"

    def browser_ws_url(self) -> str:
        """Return the browser-level WebSocket URL, discovering it on legacy builds."""
        if self.ws_path:
            return f"ws://{self.host}:{self.port}{self.ws_path}"
        info = _fetch_json(f"{self.http_base}/json/version")
        url = (info or {}).get("webSocketDebuggerUrl")
        if not url:
            raise RuntimeError(
                f"no browser WebSocket URL at {self.http_base} "
                "(is remote debugging enabled?)"
            )
        return url


def _candidate_user_data_dirs() -> list[Path]:
    """Chrome/Edge user-data directories that may hold DevToolsActivePort."""
    dirs: list[Path] = []
    for env_name in ("MYS_CHROME_USER_DATA_DIR", "CHROME_USER_DATA_DIR"):
        custom = os.getenv(env_name, "").strip()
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


def read_devtools_active_port(
    user_data_dir: str | Path,
) -> tuple[int, str | None] | None:
    """Parse ``DevToolsActivePort`` in a user-data dir.

    Returns ``(port, ws_path)`` where ``ws_path`` is the secret browser
    WebSocket path (Chrome 136+), or ``None`` on legacy builds / missing file.
    """
    port_file = Path(user_data_dir) / "DevToolsActivePort"
    try:
        lines = port_file.read_text(encoding="utf-8").splitlines()
        port = int(lines[0].strip())
        ws_path = lines[1].strip() if len(lines) > 1 else ""
    except (OSError, ValueError, IndexError):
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


def wait_for_devtools_active_port(
    user_data_dir: str | Path,
    timeout: float = LAUNCH_READY_TIMEOUT_SEC,
) -> CdpEndpoint | None:
    """Poll a freshly launched browser's user-data dir for its CDP endpoint."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        parsed = read_devtools_active_port(user_data_dir)
        if parsed:
            port, ws_path = parsed
            if _tcp_reachable(DEFAULT_CDP_HOST, port):
                return CdpEndpoint(DEFAULT_CDP_HOST, port, ws_path)
        time.sleep(0.5)
    return None


def _file_endpoints(
    user_data_dirs: list[Path] | None = None,
) -> list[tuple[int, str | None]]:
    endpoints: list[tuple[int, str | None]] = []
    for data_dir in (user_data_dirs or []) + _candidate_user_data_dirs():
        parsed = read_devtools_active_port(data_dir)
        if parsed and parsed not in endpoints:
            endpoints.append(parsed)
    return endpoints


def _probe_endpoint(
    port: int,
    file_endpoints: dict[int, str | None],
) -> CdpEndpoint | None:
    """Verify a candidate port and return its endpoint, or None."""
    if not _tcp_reachable(DEFAULT_CDP_HOST, port):
        return None
    ws_path = file_endpoints.get(port)
    if ws_path is not None:
        # New-style Chrome: verify the secret ws path answers. A handshake
        # *timeout* is not proof the port is wrong — Chrome 136+ holds the
        # connection while its remote-debugging permission prompt is on
        # screen. Trust the file in that case; the real (long-budget)
        # connection then surfaces the prompt or a genuine error.
        ep = CdpEndpoint(DEFAULT_CDP_HOST, port, ws_path)
        try:
            with CDPBrowser(ep, connect_timeout=CDP_PROBE_TIMEOUT_SEC) as browser:
                browser.send("Browser.getVersion")
            return ep
        except TimeoutError:
            return ep
        except Exception:
            return None
    info = _fetch_json(f"http://{DEFAULT_CDP_HOST}:{port}/json/version")
    if info and info.get("webSocketDebuggerUrl"):
        return CdpEndpoint(DEFAULT_CDP_HOST, port, None)
    return None


def find_existing_cdp(
    port_hint: int | None = None,
    user_data_dirs: list[Path] | None = None,
) -> CdpEndpoint | None:
    """Find an already-running browser that exposes a CDP endpoint.

    Candidates are checked in this order:
      1. env `MYS_CDP_PORT` / `CDP_PORT` (if set and numeric),
      2. the explicit `port_hint`,
      3. the default port 9222 (when reachable),
      4. the `DevToolsActivePort` file (dynamic port + secret ws path),
      5. a legacy scan of 9222 .. 9222+CDP_SCAN_RANGE-1.

    Each port is TCP-pre-checked first (fast), then verified through the
    browser WebSocket (new Chrome) or `/json/version` (legacy Chrome).
    """
    file_list = _file_endpoints(user_data_dirs)
    file_map = dict(file_list)

    explicit: list[int] = []
    for env_name in ("MYS_CDP_PORT", "CDP_PORT"):
        val = os.getenv(env_name)
        if val and val.strip().isdigit():
            explicit.append(int(val.strip()))
    if port_hint:
        explicit.append(port_hint)

    seen: set[int] = set()
    for port in explicit:
        if port in seen:
            continue
        seen.add(port)
        ep = _probe_endpoint(port, file_map)
        if ep:
            return ep

    # Default port 9222 takes priority over dynamic file discovery.
    if DEFAULT_CDP_PORT not in seen:
        seen.add(DEFAULT_CDP_PORT)
        ep = _probe_endpoint(DEFAULT_CDP_PORT, file_map)
        if ep:
            return ep

    for port, _ws_path in file_list:
        if port in seen:
            continue
        seen.add(port)
        ep = _probe_endpoint(port, file_map)
        if ep:
            return ep

    for port in range(DEFAULT_CDP_PORT, DEFAULT_CDP_PORT + CDP_SCAN_RANGE):
        if port in seen:
            continue
        seen.add(port)
        ep = _probe_endpoint(port, file_map)
        if ep:
            return ep
    return None


# ── CDP browser client ──────────────────────────────────────────────────────


def _fetch_json(url: str) -> dict | None:
    """Minimal HTTP GET helper for the CDP HTTP endpoints (no external deps)."""
    import urllib.request

    try:
        with urllib.request.urlopen(url, timeout=5) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


class CDPBrowser:
    """Synchronous CDP client over the browser-level WebSocket.

    Chrome 136+ disables the HTTP ``/json/*`` endpoints and only accepts the
    secret browser WebSocket path (line 2 of DevToolsActivePort). Pages are
    driven through ``Target.attachToTarget`` (flattened sessions), which works
    identically on legacy Chrome.
    """

    def __init__(
        self,
        endpoint: CdpEndpoint,
        timeout: float = 15,
        connect_timeout: float = CDP_CONNECT_TIMEOUT_SEC,
    ):
        import websocket

        self._endpoint = endpoint
        try:
            self._ws = websocket.create_connection(
                endpoint.browser_ws_url(),
                timeout=connect_timeout,
                suppress_origin=True,
            )
        except websocket.WebSocketTimeoutException as e:
            raise TimeoutError(
                f"CDP handshake timed out after {connect_timeout:.0f}s "
                f"(waiting for {endpoint.browser_ws_url()})"
            ) from e
        # After the handshake the per-command budget is tighter.
        self._ws.settimeout(timeout)
        self._timeout = timeout
        self._msg_id = 0
        self._events: dict[tuple[str | None, str], list[dict]] = {}

    def close(self) -> None:
        try:
            self._ws.close()
        except Exception:
            pass

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def send(
        self,
        method: str,
        params: dict | None = None,
        session_id: str | None = None,
    ) -> dict:
        """Send a CDP command (optionally session-scoped) and await its result."""
        self._msg_id += 1
        msg_id = self._msg_id
        msg: dict = {"id": msg_id, "method": method, "params": params or {}}
        if session_id:
            msg["sessionId"] = session_id
        self._ws.send(json.dumps(msg))

        deadline = time.time() + self._timeout
        while time.time() < deadline:
            resp = json.loads(self._ws.recv())
            if resp.get("method"):
                key = (resp.get("sessionId"), resp["method"])
                self._events.setdefault(key, []).append(resp.get("params", {}))
                continue
            if resp.get("id") != msg_id:
                continue
            if "error" in resp:
                err = resp["error"]
                raise RuntimeError(
                    f"CDP {method}: {err.get('message', 'unknown error')}"
                )
            return resp.get("result", {})
        raise RuntimeError(f"CDP {method}: timed out after {self._timeout:.0f}s")

    # ── Target helpers ──────────────────────────────────────────────────────

    def list_pages(self) -> list[dict]:
        """Return all page-type targets (id, title, url, ...)."""
        result = self.send("Target.getTargets")
        return [t for t in result.get("targetInfos", []) if t.get("type") == "page"]

    def create_target(self, url: str) -> str:
        result = self.send("Target.createTarget", {"url": url})
        return result.get("targetId", "")

    def activate_target(self, target_id: str) -> None:
        try:
            self.send("Target.activateTarget", {"targetId": target_id})
        except Exception:
            pass

    def close_target(self, target_id: str) -> None:
        try:
            self.send("Target.closeTarget", {"targetId": target_id})
        except Exception:
            pass

    def open_tab(self, url: str) -> str:
        """Open a new tab and bring it to the foreground."""
        target_id = self.create_target(url)
        self.activate_target(target_id)
        return target_id

    def attach(self, target_id: str) -> str:
        result = self.send(
            "Target.attachToTarget", {"targetId": target_id, "flatten": True}
        )
        return result.get("sessionId", "")

    def get_all_cookies(self, target_id: str) -> list[dict]:
        """Call page-scoped Network.getAllCookies on an existing page target."""
        session_id = self.attach(target_id)
        result = self.send("Network.getAllCookies", session_id=session_id)
        return result.get("cookies", [])


def open_new_tab(endpoint: CdpEndpoint, url: str = LOGIN_URL) -> None:
    """Open a new tab in an existing CDP browser via Target.createTarget.

    Best-effort: failures (e.g. browser not CDP-reachable) are swallowed so
    the caller can fall back to waiting on whatever pages exist.
    """
    try:
        with CDPBrowser(endpoint) as browser:
            browser.open_tab(url)
    except Exception:
        pass


def launch_login_browser(
    port: int, profile_dir: str, url: str = LOGIN_URL
) -> subprocess.Popen:
    """Launch Chrome/Edge with remote debugging on a dedicated profile.

    Opens `url` (default the miyoushe login page). The user logs in manually in
    the opened window; the process handle is returned so the caller can
    terminate it after capture. The dynamic endpoint is published to
    ``DevToolsActivePort`` inside `profile_dir`.
    """
    browser = find_browser()
    if not browser:
        raise RuntimeError("No Chrome/Edge executable found on this system.")

    cmd = [
        browser,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--remote-allow-origins=*",
        url,
    ]
    # Detach on Windows so the subprocess survives our CLI process lifetime.
    creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    return subprocess.Popen(cmd, creationflags=creationflags)


def _find_mihoyo_page(browser: CDPBrowser) -> dict | None:
    """Return the first mihoyo/miyoushe page target, or None."""
    for page in browser.list_pages():
        url = (page.get("url") or "").lower()
        if "mihoyo" in url or "miyoushe" in url:
            return page
    return None


def capture_cookies(endpoint: CdpEndpoint) -> dict[str, str]:
    """Capture all miHoYo-related cookies from the CDP browser.

    Returns a name -> value map filtered to mihoyo/miyoushe/hoyolab domains.
    """
    with CDPBrowser(endpoint) as browser:
        page = _find_mihoyo_page(browser)
        if page is None:
            return {}
        cookies = browser.get_all_cookies(page["targetId"])
    result: dict[str, str] = {}
    for c in cookies:
        domain = (c.get("domain") or "").lower()
        if any(d in domain for d in COOKIE_DOMAINS):
            result[c.get("name", "")] = c.get("value", "")
    return result


_SESSION_KEYS = (
    "stoken",
    "stoken_v2",
    "ltoken",
    "ltoken_v2",
    "cookie_token",
    "cookie_token_v2",
)
_UID_KEYS = ("stuid", "ltuid", "ltuid_v2", "account_id", "account_id_v2")

_EGO_PROBE_LOGIN_JS = """
const task = await taskSpace("mihoyo login " + Date.now());
const page = task.page("p1");
const readCookies = async () => {
  const r = await page.cdp("Network.getAllCookies", {});
  return (r.cookies || [])
    .filter((c) => PARAMS.domains.some((d) => (c.domain || "").toLowerCase().includes(d)))
    .map((c) => ({ name: c.name, value: c.value }));
};
const loggedIn = (cookies) => {
  const names = new Set(cookies.map((c) => c.name));
  return PARAMS.sessionKeys.some((k) => names.has(k)) && PARAMS.uidKeys.some((k) => names.has(k));
};
await page.goto(PARAMS.url, { timeout: 45000 });
await page.waitForTimeout(1500);
const cookies = await readCookies();
if (loggedIn(cookies)) {
  await task.finish({ keep: [] });
  emit({ status: "ok", cookies, spaceId: task.spaceId });
} else {
  emit({ status: "need_login", cookies: [], spaceId: task.spaceId });
}
"""

_EGO_WAIT_LOGIN_JS = """
const task = await taskSpace(PARAMS.spaceId);
const page = task.page("p1");
const readCookies = async () => {
  const r = await page.cdp("Network.getAllCookies", {});
  return (r.cookies || [])
    .filter((c) => PARAMS.domains.some((d) => (c.domain || "").toLowerCase().includes(d)))
    .map((c) => ({ name: c.name, value: c.value }));
};
const loggedIn = (cookies) => {
  const names = new Set(cookies.map((c) => c.name));
  return PARAMS.sessionKeys.some((k) => names.has(k)) && PARAMS.uidKeys.some((k) => names.has(k));
};
let status = "ok";
let cookies = [];
let handedOff = false;
try {
  await task.handOff();
  handedOff = true;
  await task.waitForControl({ interval: 2000, timeout: PARAMS.timeoutMs });
  handedOff = false;
  await page.waitForTimeout(3000);
  cookies = await readCookies();
  status = loggedIn(cookies) ? "ok" : "not_logged_in";
} catch (e) {
  status = handedOff ? "timeout" : "error:" + String(e && e.message || e).slice(0, 300);
}
if (!handedOff) {
  try { await task.finish({ keep: [] }); } catch (e) {}
}
emit({ status, cookies: status === "ok" ? cookies : [], spaceId: task.spaceId });
"""


def capture_cookies_via_ego(timeout: int = 300) -> dict[str, str]:
    """Read the miyoushe session cookies from Ego Lite's logged-in profile.

    If Ego Lite is not logged in, prints an instruction and hands the task
    space to the user (Ego's own rule: scripts must stop while the user is in
    control), waiting up to ``timeout`` seconds for control to return.
    """
    common_params = {
        "url": LOGIN_URL,
        "domains": list(COOKIE_DOMAINS),
        "sessionKeys": list(_SESSION_KEYS),
        "uidKeys": list(_UID_KEYS),
    }
    result = run_ego_script(_EGO_PROBE_LOGIN_JS, common_params, timeout=90)
    if result.get("status") == "need_login":
        print(
            "⏳ Ego Lite: not logged in to miyoushe yet. Please log in in the "
            "opened Ego Lite tab, then click Continue/Resume to hand control back.",
            file=sys.stderr,
            flush=True,
        )
        result = run_ego_script(
            _EGO_WAIT_LOGIN_JS,
            {
                **common_params,
                "spaceId": result["spaceId"],
                "timeoutMs": timeout * 1000,
            },
            timeout=timeout + 90,
        )
    status = str(result.get("status", ""))
    if status == "timeout":
        raise TimeoutError(
            "Login timed out. Log in to miyoushe in the Ego Lite tab, hand control "
            "back to the agent, then re-run `login`."
        )
    if status == "not_logged_in":
        raise RuntimeError(
            "Control returned but no miHoYo session cookies were found in Ego Lite. "
            "Log in to miyoushe in Ego Lite and re-run `login`."
        )
    if status != "ok":
        raise EgoError(status)
    return {c["name"]: c["value"] for c in result.get("cookies", []) if c.get("name")}


def is_logged_in(cookies: dict[str, str]) -> bool:
    """Heuristic: a full login is present when both a session token and a user id cookie exist."""
    has_session = any(
        k in cookies
        for k in (
            "stoken",
            "stoken_v2",
            "ltoken",
            "ltoken_v2",
            "cookie_token",
            "cookie_token_v2",
        )
    )
    has_uid = any(
        k in cookies
        for k in ("stuid", "ltuid", "ltuid_v2", "account_id", "account_id_v2")
    )
    return has_session and has_uid


def build_cookie_string(cookies: dict[str, str]) -> str:
    """Assemble the full cookie string from the captured (domain-filtered) cookies.

    Only authentication-relevant keys are kept, including the uid/account
    cookies (ltuid_v2, account_id_v2, mid, login_ticket, ...) that the
    sign-in and daily-note APIs require.
    """
    pairs = [
        f"{name}={value}"
        for name, value in cookies.items()
        if name in AUTH_COOKIE_KEYS and value
    ]
    return "; ".join(pairs)


def wait_for_login(
    endpoint: CdpEndpoint,
    timeout: int = 300,
) -> dict[str, str]:
    """Poll until the user completes login, then return the cookie map.

    A login only counts when the cookie set passes `is_logged_in` twice in a
    row (the trigger poll and a re-check after a short settle), so a stale or
    partial session never gets captured. Raises TimeoutError on timeout.
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        cookies = capture_cookies(endpoint)
        if is_logged_in(cookies):
            # Let the passport server finish writing the remaining cookies
            # (e.g. stoken_v2 / login_ticket / uid) before capturing the final
            # set - and require the final set to still be a complete login.
            time.sleep(3)
            final = capture_cookies(endpoint)
            if is_logged_in(final):
                return final
        time.sleep(2)
    raise TimeoutError(
        "Login timed out. No miHoYo session cookies detected in the browser. "
        "Please make sure you complete the login in the opened browser window."
    )


def ensure_device(
    cookie: str, device_id: str = "", current_fp: str = ""
) -> tuple[str, str]:
    """Bind a device fingerprint to the account; returns (device_id, device_fp).

    If no device_id is supplied a fresh one is generated. A freshly bound fp
    is what the game-record (daily note) APIs expect for the `x-rpc-device_fp`
    header, and a mismatch here is a common cause of 5003 device risk control.
    """
    from scripts.device_binding import ensure_device_bound

    if not device_id:
        device_id = str(uuid.uuid4())
    new_fp = ensure_device_bound(device_id, current_fp, cookie)
    return device_id, new_fp


def save_session(
    cookie: str, device_id: str, device_fp: str, source: str = "CDP login"
) -> None:
    """Persist the session (cookie + device) to the config directory."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    data = {
        "cookie": cookie,
        "device_id": device_id,
        "device_fp": device_fp,
        "source": source,
        "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    CONFIG_FILE.write_text(
        json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def load_session() -> dict | None:
    """Load the saved session dict (cookie/device_id/device_fp) if present.

    Delegates to CookieExtractor, the single reader of the config file, so the
    two call sites never drift apart.
    """
    return CookieExtractor.load_saved_session()


def validate_session(cookie: str, device_id: str = "", device_fp: str = "") -> bool:
    """Probe whether the cookie is still accepted by the miHoYo binding API."""
    import httpx

    from scripts.crypto import generate_ds_v2

    url = "https://api-takumi.mihoyo.com/binding/api/getUserGameRolesByCookie?game_biz=hk4e_cn"
    headers = {
        "Accept": "application/json",
        "User-Agent": MYS_USER_AGENT,
        "Cookie": cookie,
        "DS": generate_ds_v2(url),
        "X-Requested-With": "com.mihoyo.hyperion",
        "x-rpc-app_version": MYS_APP_VERSION,
        "x-rpc-client_type": "5",
        "Referer": "https://act.mihoyo.com/",
    }
    if device_id:
        headers["x-rpc-device_id"] = device_id
    if device_fp:
        headers["x-rpc-device_fp"] = device_fp
    try:
        resp = httpx.get(url, headers=headers, timeout=15)
        data = resp.json()
        return data.get("retcode") == 0
    except Exception:
        return False


def login(
    force: bool = False,
    timeout: int = 300,
    launch: bool = False,
    port: int | None = None,
) -> tuple[str, str, str]:
    """Run the interactive CDP login flow.

    Returns (cookie, device_id, device_fp).

    By default attaches to an already-running CDP browser (the
    DevToolsActivePort file, env `MYS_CDP_PORT` / `CDP_PORT`, the `port` hint,
    or a legacy scan around 9222) and opens the miyoushe page there; pass
    `launch=True` to start a fresh dedicated browser instance instead. Waits
    for the user to log in, captures cookies, binds a device fingerprint, and
    saves the session to the config file.
    """
    # If we already have a valid session, skip unless forced.
    if not force:
        existing = load_session()
        if (
            existing
            and existing.get("cookie")
            and validate_session(
                existing["cookie"],
                existing.get("device_id", ""),
                existing.get("device_fp", ""),
            )
        ):
            return (
                existing["cookie"],
                existing.get("device_id", ""),
                existing.get("device_fp", ""),
            )

    profile_dir = str(CONFIG_DIR / "chrome-profile")
    Path(profile_dir).mkdir(parents=True, exist_ok=True)

    proc: subprocess.Popen | None = None
    endpoint: CdpEndpoint | None = None

    if launch:
        cdp_port = port or find_free_port()
        proc = launch_login_browser(cdp_port, profile_dir)
        # The dynamic port (and Chrome 136+ secret ws path) is published in
        # the profile's DevToolsActivePort; fall back to the explicit port
        # when the file is unavailable.
        endpoint = wait_for_devtools_active_port(profile_dir)
        if endpoint is None:
            endpoint = CdpEndpoint(DEFAULT_CDP_HOST, cdp_port, None)
    else:
        # Preferred: Ego Lite (its profile already holds the user's sessions).
        if ego_available():
            try:
                cookies = capture_cookies_via_ego(timeout=timeout)
            except EgoError as exc:
                print(f"[warn] Ego Lite login failed ({exc}); trying the CDP browser.")
            else:
                return _finalize_session(cookies, launch=False)
        endpoint = find_existing_cdp(port_hint=port)
        if endpoint is None:
            raise RuntimeError(
                "No usable browser: Ego Lite is not installed/running and no "
                "existing CDP browser was found. Start Ego Lite, or enable remote "
                "debugging in Chrome (a DevToolsActivePort file is then written to "
                "its user-data directory and auto-discovered), or start Chrome "
                "manually, e.g.:\n"
                "  chrome.exe --remote-debugging-port=9222\n"
                "or set the MYS_CDP_PORT / CDP_PORT environment variable, or re-run "
                "with --launch to start a dedicated browser instance."
            )
        # Make sure a mihoyo tab exists so the user can log in.
        try:
            with CDPBrowser(endpoint) as browser:
                if _find_mihoyo_page(browser) is None:
                    browser.open_tab(LOGIN_URL)
        except Exception:
            pass

    try:
        cookies = wait_for_login(endpoint, timeout=timeout)
        return _finalize_session(cookies, launch=launch)
    finally:
        # Only terminate a browser instance we started ourselves.
        if proc is not None:
            try:
                proc.terminate()
            except Exception:
                pass


def _finalize_session(cookies: dict[str, str], launch: bool) -> tuple[str, str, str]:
    """Turn captured cookies into a saved session; returns (cookie, device_id, device_fp)."""
    cookie = build_cookie_string(cookies)
    if not cookie:
        raise RuntimeError(
            "Captured cookies but could not assemble a valid cookie string."
        )
    # Reuse an existing device binding if we have one; only create+bind a
    # fresh device when none exists. Changing the device on every login is
    # itself a risk-control trigger.
    saved = load_session()
    device_id = (saved or {}).get("device_id", "") if not launch else ""
    device_fp = (saved or {}).get("device_fp", "") if not launch else ""
    if not device_fp:
        device_id, device_fp = ensure_device(cookie)
    device_id = device_id or str(uuid.uuid4())
    save_session(cookie, device_id, device_fp)
    if not device_fp:
        print(
            "[warn] Device fingerprint binding failed. The daily-note API may reject "
            "requests with 5003; re-run `login` if needed."
        )
    return cookie, device_id, device_fp
