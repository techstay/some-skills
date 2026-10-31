"""Risk-control (geetest) verification for the game-record daily note APIs.

When a daily-note endpoint is blocked by per-game risk control
(retcode 1034 for Genshin, 10041 for ZZZ), the block can be cleared with the
createVerification / verifyVerification flow, after which the note request is
retried with the challenge-context headers. This mirrors gsuid_core's
`_mys_request` "dead code" handling, the battle-tested reference:

  1. ``createVerification`` (GET, ``is_high=false``, DS2) issues a geetest
     gt/challenge pair;
  2. the user solves the slider in a browser (reuses the checkin geetest page);
  3. ``verifyVerification`` (POST, geetest triple, DS2) clears the risk state
     server-side;
  4. the note request is retried with ``x-rpc-challenge`` (the fresh geetest
     challenge) plus the ``x-rpc-challenge_game`` / ``x-rpc-page`` /
     ``x-rpc-tool-verison`` context headers.

The page/tool header names and values come from gsuid_core verbatim (note the
``x-rpc-tool-verison`` misspelling, which miHoYo's own client uses).
"""

import json
from collections.abc import Callable

import httpx

from scripts.config import MYS_APP_VERSION, MYS_USER_AGENT
from scripts.crypto import generate_ds_v2

CREATE_URL = (
    "https://api-takumi-record.mihoyo.com/game_record/app/card/wapi/createVerification"
)
# is_high=false matches gsuid_core's record-endpoint verification (is_high=true
# is the BBS/discussion-endpoint variant).
CREATE_URL_WITH_PARAMS = f"{CREATE_URL}?is_high=false"
VERIFY_URL = (
    "https://api-takumi-record.mihoyo.com/game_record/app/card/wapi/verifyVerification"
)

# Per-game retcodes returned by the note endpoints when risk-controlled.
RISK_RETCODES = {1034, 10041}

# Challenge-context headers per game_biz prefix (gsuid_core values).
_GAME_CTX = {
    "hk4e": {"challenge_game": "2", "page": "v4.1.5-ys_#ys", "tool": "v4.1.5-ys"},
    "hkrpg": {"challenge_game": "6", "page": "v1.4.1-rpg_#/rpg", "tool": "v1.4.1-rpg"},
    "nap": {"challenge_game": "2", "page": "v4.1.5-ys_#ys", "tool": "v4.1.5-ys"},
    "bh3": {"challenge_game": "2", "page": "v4.1.5-ys_#ys", "tool": "v4.1.5-ys"},
}


class VerifyError(Exception):
    """Raised when a verification step fails."""


def _ctx_for(game_biz: str) -> dict[str, str]:
    for prefix, ctx in _GAME_CTX.items():
        if game_biz.startswith(prefix):
            return ctx
    return _GAME_CTX["hk4e"]


def _base_headers(
    cookie: str, device_id: str, device_fp: str, game_biz: str
) -> dict[str, str]:
    ctx = _ctx_for(game_biz)
    headers = {
        "Accept": "application/json",
        "Cookie": cookie,
        "Origin": "https://webstatic.mihoyo.com",
        "Referer": "https://webstatic.mihoyo.com/",
        "User-Agent": MYS_USER_AGENT,
        "X-Requested-With": "com.mihoyo.hyperion",
        "x-rpc-app_version": MYS_APP_VERSION,
        "x-rpc-client_type": "5",
        "x-rpc-challenge_game": ctx["challenge_game"],
        "x-rpc-page": ctx["page"],
        # miHoYo's own misspelling ("verison"), keep verbatim.
        "x-rpc-tool-verison": ctx["tool"],
    }
    if device_id:
        headers["x-rpc-device_id"] = device_id.upper()
    if device_fp:
        headers["x-rpc-device_fp"] = device_fp
    return headers


def create_verification(
    cookie: str,
    device_id: str,
    device_fp: str,
    game_biz: str,
    timeout: int = 15,
) -> dict:
    """Request a geetest gt/challenge for the blocked note endpoint.

    Returns the data dict: {gt, challenge, new_captcha}.
    """
    url = CREATE_URL_WITH_PARAMS
    headers = _base_headers(cookie, device_id, device_fp, game_biz)
    headers["DS"] = generate_ds_v2(url)
    resp = httpx.get(url, headers=headers, timeout=timeout)
    data = resp.json()
    if data.get("retcode") != 0 or not (data.get("data") or {}).get("gt"):
        raise VerifyError(
            f"createVerification failed: [{data.get('retcode')}] {data.get('message', '')}"
        )
    return data["data"]


def verify_verification(
    cookie: str,
    device_id: str,
    device_fp: str,
    game_biz: str,
    geetest_challenge: str,
    geetest_validate: str,
    geetest_seccode: str,
    timeout: int = 15,
) -> None:
    """Submit a solved geetest result to clear the risk-control state.

    The response is intentionally ignored (gsuid_core does the same): the call
    itself clears the block server-side; the subsequent note retry carries the
    challenge-context headers.
    """
    payload = {
        "geetest_challenge": geetest_challenge,
        "geetest_validate": geetest_validate,
        "geetest_seccode": geetest_seccode,
    }
    body = json.dumps(payload)
    headers = _base_headers(cookie, device_id, device_fp, game_biz)
    headers["Content-Type"] = "application/json;charset=utf-8"
    headers["DS"] = generate_ds_v2(VERIFY_URL, body)
    resp = httpx.post(
        VERIFY_URL, headers=headers, content=body.encode("utf-8"), timeout=timeout
    )
    data = resp.json()
    if data.get("retcode") != 0:
        raise VerifyError(
            f"verifyVerification failed: [{data.get('retcode')}] {data.get('message', '')}"
            f" raw={resp.text[:200]}"
        )


def challenge_retry_headers(game_biz: str, challenge: str) -> dict[str, str]:
    """Headers to attach when retrying the note request after verification."""
    ctx = _ctx_for(game_biz)
    return {
        "x-rpc-challenge": challenge,
        "x-rpc-challenge_game": ctx["challenge_game"],
        "x-rpc-page": ctx["page"],
        "x-rpc-tool-verison": ctx["tool"],
    }


def verify_and_get_challenge(
    cookie: str,
    device_id: str,
    device_fp: str,
    game_biz: str,
    notify: Callable[[str], None] | None = None,
    solve_timeout: int = 180,
) -> str | None:
    """Run the full verification flow for a risk-blocked game.

    Opens the local geetest page in a browser so the user can solve the slider,
    submits the result via verifyVerification, and returns the fresh geetest
    challenge (used as ``x-rpc-challenge`` on the note retry), or None if the
    user did not complete the captcha in time.
    """
    from scripts import checkin as checkin_mod

    if notify:
        notify(f"检测到风控（{game_biz}），正在获取验证码挑战...")
    mmt = create_verification(cookie, device_id, device_fp, game_biz)
    gt = mmt["gt"]
    challenge = mmt["challenge"]

    if notify:
        notify("请在浏览器中打开的验证窗口完成滑块验证（等待中，最长 3 分钟）...")
    result = checkin_mod.solve_geetest(gt, challenge, timeout=solve_timeout)
    if not result:
        return None
    validate, seccode, solved_challenge = result

    if notify:
        notify("滑块验证通过，正在提交验证结果...")
    verify_verification(
        cookie,
        device_id,
        device_fp,
        game_biz,
        geetest_challenge=solved_challenge or challenge,
        geetest_validate=validate,
        geetest_seccode=seccode,
    )
    return solved_challenge or challenge
