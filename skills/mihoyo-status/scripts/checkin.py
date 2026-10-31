"""Game daily check-in (event/luna) for CN miHoYo games.

Implements the luna sign-in flow for Genshin, Star Rail, Zenless Zone Zero and
Honkai Impact 3rd, following the mystool iOS path exactly:

  - luna/info and luna/sign use a DS v1 signature with the iOS salt (no body
    hashing), an iPhone device profile header set, and x-rpc-device_id;
  - the sign status is checked first so each game is only signed once a day;
  - when the API returns risk_code != 0 (geetest triggered), a browser opens
    on a local geetest page so the user can solve it manually, the validate is
    captured via CDP, and the sign request is retried with the
    x-rpc-validate / x-rpc-challenge / x-rpc-seccode headers.

Reference: nonebot-plugin-mystool `api/game_sign_api.py` + `utils/common.py`.
"""

import json
import random
import time
from pathlib import Path

import httpx

from scripts.config import (
    ACT_IDS,
    IOS_X_RPC_APP_VERSION,
    IOS_X_RPC_CHANNEL,
    IOS_X_RPC_DEVICE_MODEL,
    IOS_X_RPC_DEVICE_NAME,
    IOS_X_RPC_PLATFORM,
    IOS_X_RPC_SYS_VERSION,
    MYS_UA_IOS,
)
from scripts.crypto import generate_ds_ios

CN_REFERER = "https://webstatic.mihoyo.com/"
ACT_REFERER = "https://act.mihoyo.com/"
# Games that need the x-rpc-signgame header and act.mihoyo referer on sign.
SIGNGAME_HEADER = {"hk4e_cn": "hk4e", "nap_cn": "zzz"}

GEETEST_PAGE = Path(__file__).parent / "geetest_page.html"


class CheckInError(Exception):
    """Raised when a check-in step fails (network, risk control, ...)."""


def _luna_headers(
    cookie: str,
    device_id: str = "",
    game_biz: str = "",
    extra: dict[str, str] | None = None,
) -> dict[str, str]:
    """iOS device-profile headers used by the luna sign-in endpoints."""
    referer = CN_REFERER
    headers = {
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh-Hans;q=0.9",
        "Content-Type": "application/json;charset=utf-8",
        "User-Agent": MYS_UA_IOS,
        "Cookie": cookie,
        "Referer": referer,
        "Origin": "https://webstatic.mihoyo.com",
        "x-rpc-app_version": IOS_X_RPC_APP_VERSION,
        "x-rpc-channel": IOS_X_RPC_CHANNEL,
        "x-rpc-client_type": "5",
        "x-rpc-device_model": IOS_X_RPC_DEVICE_MODEL,
        "x-rpc-device_name": IOS_X_RPC_DEVICE_NAME,
        "x-rpc-platform": IOS_X_RPC_PLATFORM,
        "x-rpc-sys_version": IOS_X_RPC_SYS_VERSION,
    }
    if device_id:
        headers["x-rpc-device_id"] = device_id
    if game_biz in SIGNGAME_HEADER:
        headers["x-rpc-signgame"] = SIGNGAME_HEADER[game_biz]
        headers["Referer"] = ACT_REFERER
        headers["Origin"] = "https://act.mihoyo.com"
    if extra:
        headers.update(extra)
    return headers


def _luna_url(role, action: str) -> str:
    """Build the luna URL for a game role and action (info/sign/home)."""
    act_id, base, path = ACT_IDS[role.game_biz]
    if action == "info":
        return f"{base}/{path}/info?lang=zh-cn&act_id={act_id}&region={role.region}&uid={role.game_uid}"
    if action == "home":
        return f"{base}/{path}/home?lang=zh-cn&act_id={act_id}"
    return f"{base}/{path}/sign"


def get_sign_info(
    role,
    cookie: str,
    device_id: str = "",
    timeout: int = 15,
) -> dict:
    """Query luna/info; returns the data dict (contains `is_sign`)."""
    url = _luna_url(role, "info")
    headers = _luna_headers(cookie, device_id, role.game_biz)
    headers["DS"] = generate_ds_ios()
    resp = httpx.get(url, headers=headers, timeout=timeout)
    data = resp.json()
    if data.get("retcode") != 0:
        raise CheckInError(f"[{data.get('retcode')}] {data.get('message', 'unknown')}")
    return data.get("data", {})


def sign_game(
    role,
    cookie: str,
    device_id: str = "",
    timeout: int = 15,
    verify_headers: dict[str, str] | None = None,
) -> dict:
    """POST luna/sign; returns the response data dict.

    If `verify_headers` (x-rpc-validate/challenge/seccode) is provided they are
    attached to retry the request after a geetest verification.
    """
    url = _luna_url(role, "sign")
    body = {
        "act_id": ACT_IDS[role.game_biz][0],
        "region": role.region,
        "uid": role.game_uid,
    }
    headers = _luna_headers(cookie, device_id, role.game_biz)
    headers["DS"] = generate_ds_ios()
    if verify_headers:
        headers.update(verify_headers)

    resp = httpx.post(url, json=body, headers=headers, timeout=timeout)
    data = resp.json()
    if data.get("retcode") != 0:
        raise CheckInError(f"[{data.get('retcode')}] {data.get('message', 'unknown')}")
    return data.get("data", {})


def get_sign_reward(
    role,
    cookie: str,
    device_id: str = "",
    timeout: int = 15,
) -> str | None:
    """Fetch the reward granted for the current sign day from luna/home.

    Returns the reward name or None (no DS required for this endpoint).
    """
    url = _luna_url(role, "home")
    headers = _luna_headers(cookie, device_id, role.game_biz)
    try:
        resp = httpx.get(url, headers=headers, timeout=timeout)
        data = resp.json()
        if data.get("retcode") != 0:
            return None
        d = data.get("data", {})
        awards = d.get("awards") or []
        total_sign_day = int(d.get("total_sign_day") or 0)
        if not awards:
            return None
        idx = max(0, min(total_sign_day, len(awards)) - 1)
        return awards[idx].get("name")
    except Exception:
        return None


def _needs_verification(data: dict) -> bool:
    """True when a sign response carries a non-zero risk_code (geetest needed)."""
    risk_code = data.get("risk_code")
    return risk_code not in (None, 0)


def _start_geetest_server():
    """Serve the geetest solve page over local HTTP.

    geetest's API rejects requests from `file://` pages (Origin: null), so the
    page must be served from a real http origin. Returns (server, port).
    """
    import http.server
    import threading

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = GEETEST_PAGE.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, server.server_address[1]


def _parse_geetest_title(title: str) -> tuple[str, tuple[str, str, str] | None]:
    """Map a geetest page title to ``(state, data)``.

    The page publishes its state in ``document.title``:
      state: "absent" | "loading" | "ready" | "result" | "error:<code>"
      data:  (validate, seccode, geetest_challenge) when state == "result",
             else None
    """
    if title.startswith("geetest-result:"):
        try:
            # The page publishes the result as JSON in the title; older
            # Chrome /json endpoints HTML-escaped titles, but Target
            # targets return raw text — unescape defensively anyway.
            import html

            result = json.loads(html.unescape(title[len("geetest-result:") :]))
            # gt.js getValidate() returns {geetest_challenge, geetest_validate,
            # geetest_seccode}; accept both key styles for safety. The
            # geetest_challenge here is a *fresh* value (geetest v3 issues a
            # new challenge on success) and is what verifyVerification expects.
            validate = result.get("geetest_validate") or result.get("validate") or ""
            seccode = result.get("geetest_seccode") or result.get("seccode") or ""
            challenge = result.get("geetest_challenge") or result.get("challenge") or ""
            if validate:
                return "result", (
                    validate,
                    seccode or f"{validate}|jordan",
                    challenge,
                )
        except Exception:
            pass
    elif title.startswith("geetest-error:"):
        return f"error:{title[len('geetest-error:') :]}", None
    elif title == "geetest-ready":
        return "ready", None
    elif title == "geetest-loading":
        return "loading", None
    return "absent", None


def _read_geetest_state(browser) -> tuple[str, tuple[str, str, str] | None]:
    """Read the geetest page state from the CDP browser via Target.getTargets."""
    try:
        targets = browser.list_pages()
    except Exception:
        return "absent", None
    for t in targets:
        state, data = _parse_geetest_title(t.get("title", ""))
        if state != "absent":
            return state, data
    return "absent", None


_EGO_GEETEST_JS = """
const task = await taskSpace("mihoyo geetest " + Date.now());
const page = task.page("p1");
let status = "ok";
let title = "";
let handedOff = false;
try {
  await page.goto(PARAMS.url, { timeout: 30000 });
  // Give the page a moment to either initialise or report an init error.
  for (let i = 0; i < 20; i++) {
    title = await page.title();
    if (title === "geetest-ready" || title.startsWith("geetest-error:")) break;
    await page.waitForTimeout(500);
  }
  if (!title.startsWith("geetest-error:")) {
    notice("Ego Lite: solve the geetest slider in the open tab, then hand control back to the agent.");
    await task.handOff();
    handedOff = true;
    await task.waitForControl({ interval: 2000, timeout: PARAMS.timeoutMs });
    handedOff = false;
    title = await page.title();
  }
} catch (e) {
  status = handedOff ? "timeout" : "error:" + String(e && e.message || e).slice(0, 300);
}
if (!handedOff) {
  try { await task.finish({ keep: [] }); } catch (e) {}
}
emit({ status, title, spaceId: task.spaceId });
"""


def _solve_geetest_via_ego(url: str, timeout: int) -> tuple[str, str, str] | None:
    """Open the geetest page in Ego Lite and wait for the user to solve it.

    Ego requires scripts to stop while the user is in control, so the space is
    handed off and the script waits for control to return before reading the
    result from the page title. Returns None on timeout.
    """
    from scripts.ego_browser import EgoError, run_ego_script

    print(
        "⏳ Ego Lite: opening geetest verification tab — please solve the "
        "slider and click Continue/Resume to hand control back.",
        flush=True,
    )
    result = run_ego_script(
        _EGO_GEETEST_JS,
        {"url": url, "timeoutMs": timeout * 1000},
        timeout=timeout + 120,
    )
    status = str(result.get("status", ""))
    if status == "timeout":
        return None
    if status != "ok":
        raise EgoError(f"Ego Lite geetest step failed: {status}")
    state, data = _parse_geetest_title(str(result.get("title", "")))
    if state == "result":
        return data
    if state.startswith("error"):
        raise CheckInError(f"geetest page init failed: {state}")
    return None


def _kill_process_tree(proc) -> None:
    """Terminate a launched browser process together with its children."""
    import subprocess as sp
    import sys

    try:
        proc.terminate()
    except Exception:
        pass
    if sys.platform == "win32":
        try:
            sp.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                check=False,
                capture_output=True,
            )
        except Exception:
            pass


def _close_geetest_tab(browser, url_prefix: str) -> None:
    """Close the geetest tab in an existing CDP browser (best-effort)."""
    try:
        for t in browser.list_pages():
            if t.get("url", "").startswith(url_prefix):
                browser.close_target(t["targetId"])
                break
    except Exception:
        pass


def solve_geetest(
    gt: str, challenge: str, timeout: int = 180
) -> tuple[str, str, str] | None:
    """Open the local geetest page (served over HTTP) and wait for the user.

    Browser preference: Ego Lite first, then an already-running CDP browser;
    raises CheckInError when neither browser is available.

    Returns (validate, seccode, geetest_challenge) or None on timeout. Raises
    CheckInError when the page reports an initialization error (gt.js load
    failure, geetest rejection, ...).
    """
    from scripts.auth import CDPBrowser, find_existing_cdp
    from scripts.ego_browser import EgoError, ego_available

    server, http_port = _start_geetest_server()
    url = f"http://127.0.0.1:{http_port}/geetest.html?gt={gt}&challenge={challenge}"

    browser = None
    try:
        ego_err: Exception | None = None
        if ego_available():
            try:
                return _solve_geetest_via_ego(url, timeout=timeout)
            except EgoError as exc:
                ego_err = exc
                print(
                    f"[warn] Ego Lite geetest failed ({exc}); trying the CDP browser."
                )

        endpoint = find_existing_cdp()
        if not endpoint:
            prefix = (
                f"Ego Lite failed ({ego_err}) and "
                if ego_err
                else "Ego Lite is not installed/running and "
            )
            raise CheckInError(
                f"No usable browser: {prefix}no existing CDP browser was found. "
                "Start Ego Lite or a Chrome/Edge with remote debugging enabled, "
                "then retry."
            )
        browser = CDPBrowser(endpoint)
        browser.open_tab(url)

        deadline = time.time() + timeout
        while time.time() < deadline:
            state, data = _read_geetest_state(browser)
            if state == "result":
                return data
            if state.startswith("error"):
                raise CheckInError(f"geetest page init failed: {state}")
            time.sleep(2)
        return None
    finally:
        if browser is not None:
            _close_geetest_tab(browser, f"http://127.0.0.1:{http_port}/")
            browser.close()
        try:
            server.shutdown()
        except Exception:
            pass


def manual_verify(
    gt: str, challenge: str, validate: str | None = None
) -> dict[str, str] | None:
    """Complete a geetest verification for the given gt/challenge.

    Returns the headers to attach on the retry request:
      {x-rpc-validate, x-rpc-challenge, x-rpc-seccode}
    or None if verification could not be completed.

    If `validate` is given (from the `verify` CLI command), the browser step is
    skipped.
    """
    if not validate:
        result = solve_geetest(gt, challenge)
        if not result:
            return None
        validate, seccode, _ = result
    else:
        seccode = f"{validate}|jordan"

    return {
        "x-rpc-validate": validate,
        "x-rpc-challenge": challenge,
        "x-rpc-seccode": seccode,
    }


def checkin_one(
    role,
    cookie: str,
    device_id: str = "",
    allow_manual_verify: bool = True,
) -> dict:
    """Check in a single role. Returns a result dict for reporting."""
    biz = role.game_biz
    label = f"{role.nickname} ({role.game_uid})" if role.nickname else role.game_uid

    # Skip if already signed today.
    try:
        info = get_sign_info(role, cookie, device_id)
        if info.get("is_sign") == 1:
            return {
                "game": biz,
                "uid": role.game_uid,
                "label": label,
                "status": "already-signed",
            }
    except CheckInError as exc:
        return {
            "game": biz,
            "uid": role.game_uid,
            "label": label,
            "status": "error",
            "message": f"info failed: {exc}",
        }

    # Sign with bounded retries; solve geetest manually when triggered.
    for attempt in range(3):
        try:
            data = sign_game(role, cookie, device_id)
            if not _needs_verification(data):
                award = get_sign_reward(role, cookie, device_id)
                return {
                    "game": biz,
                    "uid": role.game_uid,
                    "label": label,
                    "status": "signed",
                    "award": award,
                }
            # risk_code != 0 -> geetest triggered
            if not allow_manual_verify:
                return {
                    "game": biz,
                    "uid": role.game_uid,
                    "label": label,
                    "status": "verify-needed",
                }
            vh = manual_verify(data.get("gt", ""), data.get("challenge", ""))
            if not vh:
                return {
                    "game": biz,
                    "uid": role.game_uid,
                    "label": label,
                    "status": "verify-needed",
                }
            data = sign_game(role, cookie, device_id, verify_headers=vh)
            if not _needs_verification(data):
                return {
                    "game": biz,
                    "uid": role.game_uid,
                    "label": label,
                    "status": "signed",
                }
            return {
                "game": biz,
                "uid": role.game_uid,
                "label": label,
                "status": "verify-needed",
            }
        except CheckInError as exc:
            if attempt >= 2:
                return {
                    "game": biz,
                    "uid": role.game_uid,
                    "label": label,
                    "status": "error",
                    "message": str(exc),
                }
            time.sleep(2)
        except httpx.HTTPError as exc:
            if attempt >= 2:
                return {
                    "game": biz,
                    "uid": role.game_uid,
                    "label": label,
                    "status": "error",
                    "message": f"network: {exc}",
                }
            time.sleep(3)
    return {
        "game": biz,
        "uid": role.game_uid,
        "label": label,
        "status": "error",
        "message": "max retries",
    }


def checkin_games(
    client,
    cookie: str,
    device_id: str = "",
    game_filter: list[str] | None = None,
    allow_manual_verify: bool = True,
    pacing: tuple = (2, 8),
    regions: set[str] | None = None,
) -> list[dict]:
    """Check in one role per bound CN game with human-like pacing.

    `client` is a MiHoYoClient used to list bound roles. `game_filter` may be a
    list of game_biz values (e.g. ["hk4e_cn"]); defaults to all CN games.
    `regions` restricts which server regions are queried when listing roles.
    """
    if regions is not None and "cn" not in regions:
        return []
    roles = client.get_game_roles(biz_list=game_filter, regions=regions)
    results: list[dict] = []
    handled: set = set()
    targets = [
        r
        for r in roles
        if r.game_biz in ACT_IDS and (not game_filter or r.game_biz in game_filter)
    ]
    for role in targets:
        biz = role.game_biz
        if biz in handled:
            continue
        handled.add(biz)
        results.append(checkin_one(role, cookie, device_id, allow_manual_verify))
        if len(handled) < len({r.game_biz for r in targets}):
            time.sleep(random.uniform(*pacing))
    return results
