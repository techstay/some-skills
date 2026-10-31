"""Browser cookie cache and browser cookie export (Ego Lite first, Chrome CDP second).

The download pipeline always passes a cookie file to yt-dlp. Cookies are
cached as Netscape-format files in the skill's ``cookies/`` directory, one file
per site. When the cached file is missing or contains an expired cookie, the
module exports a fresh copy from a running browser — no manual browser
interaction required.

Browser preference: Ego Lite (``ego-browser`` CLI, see ``scripts/ego_browser.py``)
when installed and running, otherwise the always-on Chrome instance over the
DevTools Protocol (CDP). When neither is available a ``BrowserUnavailableError``
is raised so the CLI can exit with a clear error instead of downloading
anonymously.

Why CDP instead of ``--cookies-from-browser``: Chrome 127+ uses app-bound
encryption for its cookie store, and the cookie DB is locked while the browser
runs, so direct file access is unreliable on Windows.

Endpoint discovery: the port (and, on Chrome 136+, the secret browser
WebSocket path) is read from the ``DevToolsActivePort`` file Chrome writes
into its user-data directory — see ``config.resolve_cdp``.
"""

import json
import time
import urllib.request
from pathlib import Path
from typing import Self
from urllib.parse import urlparse

from loguru import logger

from scripts.config import (
    CDP_CONNECT_TIMEOUT_SEC,
    CDP_NAV_TIMEOUT_SEC,
    CDP_SETTLE_SEC,
    DEFAULT_COOKIES_DIR,
    resolve_cdp,
)
from scripts.ego_browser import EgoError, ego_available, run_ego_script


class BrowserUnavailableError(RuntimeError):
    """Neither Ego Lite nor a CDP-enabled Chrome/Edge is available."""


NETSCAPE_HEADER = "# Netscape HTTP Cookie File"

# Critical login-session cookies per site. Expiry of any of these invalidates
# the cache and triggers a fresh CDP export. Short-lived anti-bot tickets are
# deliberately excluded so they cannot force a needless browser refresh.
CRITICAL_COOKIES: dict[str, frozenset[str]] = {
    "bilibili.com": frozenset({"SESSDATA", "bili_jct", "DedeUserID"}),
    "youtube.com": frozenset({"SID", "SSID", "APISID", "SAPISID", "__Secure-1PAPISID"}),
}

# Known noise cookies whose expiry should never invalidate the cache. These
# names are also skipped when logging non-critical expiry warnings.
IGNORED_COOKIES: dict[str, frozenset[str]] = {
    "bilibili.com": frozenset({"bili_ticket", "bili_ticket_expires"}),
}

# Second-level suffixes that need three labels to reach the registrable domain
# (e.g. "bbc.co.uk" -> "bbc.co.uk", "www.bilibili.com" -> "bilibili.com").
_TWO_LABEL_SUFFIXES = frozenset(
    {
        "co",
        "com",
        "org",
        "net",
        "gov",
        "edu",
        "ac",
        "or",
        "ne",
        "gob",
        "gouv",
        "nom",
    }
)


# ── Domain helpers ───────────────────────────────────────────────────────────


def base_domain(host: str) -> str:
    """Return the registrable-ish domain for a hostname (www.bilibili.com -> bilibili.com)."""
    host = host.lower().strip().rstrip(".")
    labels = [lbl for lbl in host.split(".") if lbl]
    if len(labels) <= 2:
        return ".".join(labels)
    if labels[-2] in _TWO_LABEL_SUFFIXES:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def cookie_path_for(url: str, cookies_dir: Path | None = None) -> Path:
    """Return the cache path for a URL's site cookies."""
    host = urlparse(url).hostname or ""
    domain = base_domain(host) or "default"
    cookies_dir = cookies_dir or DEFAULT_COOKIES_DIR
    return cookies_dir / f"{domain}.txt"


# ── Netscape cookie file handling ────────────────────────────────────────────


def _clean(value: str) -> str:
    """Collapse whitespace so a cookie value cannot break Netscape columns."""
    return " ".join(str(value).split())


def read_netscape(path: Path) -> list[dict]:
    """Parse a Netscape cookie file into a list of cookie dicts."""
    cookies: list[dict] = []
    if not path.exists():
        return cookies
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.rstrip("\r\n")
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) != 7:
            parts = line.split()
        if len(parts) != 7:
            continue
        domain, _flag, path_value, secure, expires, name, value = parts
        try:
            expires_int = int(float(expires))
        except ValueError:
            expires_int = 0
        cookies.append(
            {
                "domain": domain,
                "path": path_value or "/",
                "secure": secure.upper() == "TRUE",
                "expires": expires_int,
                "name": name,
                "value": value,
            }
        )
    return cookies


def write_netscape(path: Path, cookies: list[dict]) -> None:
    """Write cookies to a Netscape-format cookie file."""
    lines = [NETSCAPE_HEADER]
    for ck in cookies:
        name = _clean(ck.get("name", ""))
        if not name:
            continue
        domain = _clean(ck.get("domain", ""))
        flag = "TRUE" if domain.startswith(".") else "FALSE"
        secure = "TRUE" if ck.get("secure") else "FALSE"
        expires = int(ck.get("expires") or 0)
        lines.append(
            "\t".join(
                [
                    domain,
                    flag,
                    _clean(ck.get("path") or "/"),
                    secure,
                    str(max(expires, 0)),
                    name,
                    _clean(ck.get("value", "")),
                ]
            )
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def cookie_issue(path: Path, domain: str | None = None) -> str | None:
    """Return None if the cached cookie file is usable, else the reason it is not.

    For known sites only the expiry of critical login-session cookies counts:
    short-lived anti-bot tickets (e.g. Bilibili's ``bili_ticket``) expiring on
    their own no longer force a CDP refresh. Unknown sites keep the original
    conservative "any expired cookie" behaviour.
    """
    if not path.exists():
        return "missing"
    cookies = read_netscape(path)
    if not cookies:
        return "empty"

    domain = (domain or path.stem).lower()
    critical = CRITICAL_COOKIES.get(domain)
    ignored = IGNORED_COOKIES.get(domain, frozenset())
    now = int(time.time())

    if critical is None:
        expired = [ck["name"] for ck in cookies if 0 < ck["expires"] <= now]
        if expired:
            return (
                f"expired ({', '.join(expired[:3])}{'...' if len(expired) > 3 else ''})"
            )
        return None

    # A critical cookie with a real expiry stamp that has passed is stale. A
    # session cookie (Netscape writes expires=0 for it, and CDP reports -1)
    # cannot be validated offline at all — its browser-side session may still
    # be alive or long gone — so for the *critical* login cookies it is treated
    # as unverifiable and triggers a fresh CDP export rather than silently
    # downloading with a possibly dead login.
    stale_critical = [
        ck["name"] for ck in cookies if ck["name"] in critical and ck["expires"] <= now
    ]
    if stale_critical:
        return f"expired critical ({', '.join(stale_critical)})"

    expired_other = [
        ck["name"]
        for ck in cookies
        if ck["name"] not in critical
        and ck["name"] not in ignored
        and 0 < ck["expires"] <= now
    ]
    if expired_other:
        shown = ", ".join(expired_other[:3])
        if len(expired_other) > 3:
            shown += "..."
        logger.warning(
            f"cached cookies {path.name}: non-critical cookie(s) expired but ignored "
            f"({shown}); critical login cookies still valid"
        )
    return None


# ── CDP (DevTools Protocol) client ───────────────────────────────────────────


def cdp_base_url(host: str, port: int) -> str:
    return f"http://{host}:{port}"


def _legacy_browser_ws_url(host: str, port: int) -> str | None:
    """Fetch the browser WebSocket URL from a legacy Chrome's /json/version."""
    url = f"{cdp_base_url(host, port)}/json/version"
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:
            info = json.loads(resp.read().decode("utf-8"))
        return info.get("webSocketDebuggerUrl")
    except Exception:
        return None


class CDPBrowser:
    """Minimal synchronous CDP client over the browser-level WebSocket.

    Chrome 136+ disables the HTTP ``/json/*`` discovery endpoints and only
    accepts the secret browser WebSocket path (line 2 of
    ``DevToolsActivePort``). Pages are therefore driven entirely through the
    browser endpoint via ``Target.createTarget`` / ``Target.attachToTarget``
    (flattened sessions), which also works unchanged on legacy Chrome.
    """

    def __init__(
        self,
        host: str,
        port: int,
        ws_path: str | None = None,
        timeout: float = CDP_NAV_TIMEOUT_SEC,
        connect_timeout: float = CDP_CONNECT_TIMEOUT_SEC,
    ):
        from websocket import create_connection

        if ws_path:
            ws_url = f"ws://{host}:{port}{ws_path}"
        else:
            ws_url = _legacy_browser_ws_url(host, port) or ""
        if not ws_url:
            raise RuntimeError(
                f"no browser WebSocket endpoint found at {cdp_base_url(host, port)}"
            )
        # The handshake may block while Chrome shows its remote-debugging
        # permission prompt (Chrome 136+), so it gets a longer budget than
        # individual commands.
        self._ws = create_connection(
            ws_url, timeout=connect_timeout, suppress_origin=True
        )
        self._ws.settimeout(timeout)
        self._timeout = timeout
        self._msg_id = 0
        # Events observed while waiting for a command response are buffered
        # keyed by (session_id, event name) so wait_event never misses them.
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
            raw = self._ws.recv()
            if not raw:
                break
            parsed = json.loads(raw)
            if parsed.get("method"):
                key = (parsed.get("sessionId"), parsed["method"])
                self._events.setdefault(key, []).append(parsed.get("params", {}))
                continue
            if parsed.get("id") != msg_id:
                continue
            if "error" in parsed:
                err = parsed["error"]
                raise RuntimeError(
                    f"CDP {method}: {err.get('message', 'unknown error')}"
                )
            return parsed.get("result", {})
        raise RuntimeError(f"CDP {method}: timed out after {self._timeout:.0f}s")

    def wait_event(
        self,
        event: str,
        session_id: str | None = None,
        timeout: float | None = None,
    ) -> dict | None:
        """Wait for a CDP event, consuming buffered events first."""
        from websocket import WebSocketTimeoutException

        key = (session_id, event)
        buffered = self._events.get(key)
        if buffered:
            return buffered.pop(0)

        deadline = time.time() + (timeout or self._timeout)
        while time.time() < deadline:
            remaining = deadline - time.time()
            if remaining <= 0:
                break
            self._ws.settimeout(remaining)
            try:
                raw = self._ws.recv()
            except WebSocketTimeoutException:
                return None
            except OSError:
                return None
            if not raw:
                return None
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if parsed.get("method"):
                ev_key = (parsed.get("sessionId"), parsed["method"])
                if ev_key == key:
                    return parsed.get("params", {})
                self._events.setdefault(ev_key, []).append(parsed.get("params", {}))
        return None

    # ── Target helpers ──────────────────────────────────────────────────────

    def get_version(self) -> dict:
        return self.send("Browser.getVersion")

    def create_target(self, url: str = "about:blank") -> str:
        result = self.send("Target.createTarget", {"url": url})
        target_id = result.get("targetId", "")
        if not target_id:
            raise RuntimeError("Target.createTarget returned no target id")
        return target_id

    def close_target(self, target_id: str) -> None:
        try:
            self.send("Target.closeTarget", {"targetId": target_id})
        except Exception:
            pass

    def attach(self, target_id: str) -> str:
        result = self.send(
            "Target.attachToTarget", {"targetId": target_id, "flatten": True}
        )
        session_id = result.get("sessionId", "")
        if not session_id:
            raise RuntimeError("Target.attachToTarget returned no session id")
        return session_id


def _connect_browser(
    host: str | None,
    port: int | None,
    connect_timeout: float = CDP_CONNECT_TIMEOUT_SEC,
    command_timeout: float = CDP_NAV_TIMEOUT_SEC,
) -> CDPBrowser:
    """Resolve the CDP endpoint and open a browser-level CDP connection."""
    resolved_host, resolved_port, ws_path = resolve_cdp(host, port)
    return CDPBrowser(
        resolved_host,
        resolved_port,
        ws_path,
        timeout=command_timeout,
        connect_timeout=connect_timeout,
    )


def cdp_reachable(
    host: str | None = None,
    port: int | None = None,
    connect_timeout: float = CDP_CONNECT_TIMEOUT_SEC,
) -> bool:
    """True if a Chrome instance answers CDP at the resolved endpoint.

    The handshake budget is long because Chrome 136+ may be showing its
    remote-debugging permission prompt instead of answering immediately.
    """
    try:
        with _connect_browser(host, port, connect_timeout=connect_timeout) as browser:
            browser.get_version()
        return True
    except Exception:
        return False


def cdp_user_agent(
    host: str | None = None,
    port: int | None = None,
    connect_timeout: float = CDP_CONNECT_TIMEOUT_SEC,
) -> str | None:
    """Return the running Chrome's User-Agent so yt-dlp matches the cookies."""
    try:
        with _connect_browser(host, port, connect_timeout=connect_timeout) as browser:
            return browser.get_version().get("userAgent")
    except Exception:
        return None


# ── Ego Lite (preferred) ─────────────────────────────────────────────────────

# User-Agent seen during the last Ego export, reused for yt-dlp's headers.
_ego_user_agent: str | None = None

_EGO_EXPORT_JS = """
const task = await taskSpace("video-summarizer cookies " + Date.now());
try {
  const page = task.page("p1");
  await page.goto(PARAMS.url, { timeout: PARAMS.navTimeoutMs });
  // Let deferred page scripts set/refresh cookies (e.g. bili_ticket).
  await page.waitForTimeout(PARAMS.settleMs);
  const result = await page.cdp("Network.getCookies", { urls: [PARAMS.url] });
  const ua = await page.evaluate(() => navigator.userAgent);
  emit({ cookies: result.cookies || [], userAgent: ua });
} finally {
  await task.finish({ keep: [] });
}
"""

_EGO_UA_JS = """
const task = await taskSpace("video-summarizer ua " + Date.now());
try {
  const info = await task.cdp("Browser.getVersion", {});
  emit({ userAgent: info.userAgent || null });
} finally {
  await task.finish({ keep: [] });
}
"""


def export_cookies_via_ego(url: str) -> list[dict]:
    """Export cookies for ``url`` from Ego Lite.

    Opens a fresh task space (its own tab, the user's tabs are never touched),
    loads the URL, reads the cookies over the page's CDP session and closes the
    space again.
    """
    global _ego_user_agent
    result = run_ego_script(
        _EGO_EXPORT_JS,
        {
            "url": url,
            "navTimeoutMs": int(CDP_NAV_TIMEOUT_SEC * 1000),
            "settleMs": int(max(CDP_SETTLE_SEC, 0) * 1000),
        },
        timeout=CDP_CONNECT_TIMEOUT_SEC + CDP_NAV_TIMEOUT_SEC + 30,
    )
    if result.get("userAgent"):
        _ego_user_agent = result["userAgent"]
    return result.get("cookies", [])


def browser_user_agent() -> str | None:
    """User-Agent of the preferred browser (Ego Lite, then CDP) or None."""
    if _ego_user_agent:
        return _ego_user_agent
    if ego_available():
        try:
            ua = run_ego_script(_EGO_UA_JS, timeout=60).get("userAgent")
            if ua:
                return ua
        except EgoError as e:
            logger.debug(f"Ego user-agent lookup failed: {e}")
    return cdp_user_agent()


def export_cookies_via_cdp(
    url: str,
    host: str | None = None,
    port: int | None = None,
) -> list[dict]:
    """Export cookies for ``url`` out of the running Chrome instance.

    Opens a brand-new tab on the URL (the user's own tabs are never touched),
    waits for load so JS-issued cookies such as Bilibili's ``bili_ticket`` are
    present, reads them over CDP, then closes exactly the tab created here.
    """
    with _connect_browser(host, port) as browser:
        target_id = browser.create_target("about:blank")
        try:
            session_id = browser.attach(target_id)
            browser.send("Page.enable", session_id=session_id)
            browser.send("Network.enable", session_id=session_id)
            browser.send("Page.navigate", {"url": url}, session_id=session_id)
            browser.wait_event(
                "Page.loadEventFired",
                session_id=session_id,
                timeout=CDP_NAV_TIMEOUT_SEC,
            )
            # Let deferred page scripts set/refresh cookies before reading them.
            if CDP_SETTLE_SEC > 0:
                time.sleep(CDP_SETTLE_SEC)
            result = browser.send(
                "Network.getCookies", {"urls": [url]}, session_id=session_id
            )
        finally:
            browser.close_target(target_id)

    return result.get("cookies", [])


# ── Public entrypoint ────────────────────────────────────────────────────────


def ensure_cookies(
    url: str,
    cookies_dir: Path | None = None,
    cookies: Path | None = None,
    refresh: bool = False,
    host: str | None = None,
    port: int | None = None,
) -> Path | None:
    """Return a usable Netscape cookie file path for ``url``, or None.

    Order of operations:
      1. An explicit ``cookies`` path is used as-is (validated for existence).
      2. Otherwise the cached ``cookies/<domain>.txt`` is validated; a fresh
         export happens only when it is missing, empty, or holds an expired
         cookie — or when ``refresh`` is True.
      3. If the CDP export fails, the stale cache is still returned so the
         download can be attempted instead of aborting outright.
    """
    if cookies is not None:
        if not cookies.exists():
            logger.error(f"cookie file not found: {cookies}")
            return None
        return cookies

    cookies_dir = cookies_dir or DEFAULT_COOKIES_DIR
    target = cookie_path_for(url, cookies_dir)

    issue = "forced refresh" if refresh else cookie_issue(target)
    if issue is None:
        logger.debug(f"using cached cookies: {target}")
        return target

    logger.info(
        f"cached cookies {target.name} unusable ({issue}) — exporting from browser"
    )

    exported = _export_from_best_browser(url, host, port)
    if exported:
        write_netscape(target, exported)
        logger.info(f"exported {len(exported)} cookies → {target}")
        return target

    # A browser answered but returned nothing usable: keep the old cache.
    if target.exists() and read_netscape(target):
        logger.warning(f"falling back to cached cookies: {target}")
        return target
    logger.warning("continuing without cookies (site may block the download)")
    return None


def _export_from_best_browser(
    url: str, host: str | None, port: int | None
) -> list[dict]:
    """Export cookies from Ego Lite, else CDP Chrome; raise if neither exists.

    Returns an empty list when a browser was reachable but yielded no cookies.
    """
    errors: list[str] = []
    reachable = False

    if ego_available():
        reachable = True
        logger.info("browser: Ego Lite")
        try:
            exported = export_cookies_via_ego(url)
            if exported:
                return exported
            errors.append("Ego Lite returned no cookies for this URL")
        except EgoError as e:
            errors.append(f"Ego Lite export failed: {e}")
        logger.warning(errors[-1] + " — trying the CDP browser")
    else:
        logger.info("Ego Lite not available — trying the CDP browser")

    logger.info(
        "if Chrome shows a remote-debugging permission prompt, click 'Allow' "
        "(it can take up to ~60s for the first connection)"
    )
    try:
        resolved_host, resolved_port, _ = resolve_cdp(host, port)
        if cdp_reachable(host, port):
            reachable = True
            exported = export_cookies_via_cdp(url, host=host, port=port)
            if exported:
                return exported
            errors.append("CDP returned no cookies for this URL")
        else:
            errors.append(
                "Chrome DevTools endpoint not reachable at "
                f"{cdp_base_url(resolved_host, resolved_port)}"
            )
    except Exception as e:
        errors.append(f"CDP cookie export failed: {e}")

    if not reachable:
        raise BrowserUnavailableError(
            "No usable browser: Ego Lite is not installed/running and no "
            "CDP-enabled Chrome/Edge was found. Details: " + "; ".join(errors)
        )
    for message in errors:
        logger.warning(message)
    return []


def refresh_cookies(
    url: str,
    cookies_dir: Path | None = None,
    cookies: Path | None = None,
    host: str | None = None,
    port: int | None = None,
) -> Path | None:
    """Force a fresh CDP export, ignoring any existing cache."""
    return ensure_cookies(
        url,
        cookies_dir=cookies_dir,
        cookies=cookies,
        refresh=True,
        host=host,
        port=port,
    )
