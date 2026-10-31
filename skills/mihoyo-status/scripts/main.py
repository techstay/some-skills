"""CLI Entrypoint for mihoyo-status skill."""

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Annotated

import cyclopts
from rich.console import Console

from scripts import auth, record_verify
from scripts import checkin as checkin_mod
from scripts.client import MiHoYoClient, miHoYoApiException
from scripts.config import BBS_ENV_KEYS, PAUSED_STATUS_GAME_BIZ
from scripts.cookie_extractor import CookieExtractor
from scripts.formatter import render_checkin_results, render_role_status

app = cyclopts.App(
    name="mihoyo-status",
    help="Query stamina, daily status, and timers for miHoYo games from local sessions.",
    version="1.2.0",
)
console = Console()


def _parse_game_filter(game: str | None) -> list[str] | None:
    """Map a user-supplied game name to a list of game_biz values.

    Matching is exact against an alias table (whole word), so values like
    "keys" or "mystery" are not misread as game names.
    """
    aliases = {
        "genshin": ["hk4e_cn", "hk4e_global"],
        "ys": ["hk4e_cn", "hk4e_global"],
        "原神": ["hk4e_cn", "hk4e_global"],
        "starrail": ["hkrpg_cn", "hkrpg_global"],
        "sr": ["hkrpg_cn", "hkrpg_global"],
        "星铁": ["hkrpg_cn", "hkrpg_global"],
        "星穹铁道": ["hkrpg_cn", "hkrpg_global"],
        "hkrpg": ["hkrpg_cn", "hkrpg_global"],
        "zzz": ["nap_cn", "nap_global"],
        "nap": ["nap_cn", "nap_global"],
        "绝区零": ["nap_cn", "nap_global"],
        "bh3": ["bh3_cn", "bh3_global"],
        "崩坏3": ["bh3_cn", "bh3_global"],
        "崩坏三": ["bh3_cn", "bh3_global"],
        "honkai3": ["bh3_cn", "bh3_global"],
    }
    if not game:
        return None
    key = game.strip().lower()
    if key in aliases:
        return aliases[key]
    console.print(f"[bold red]Unknown game: {game}[/bold red]")
    sys.exit(1)


def _filter_paused_status_roles(
    roles: list, biz_filter: list[str] | None
) -> tuple[list, list]:
    """Split roles into (active, skipped) based on PAUSED_STATUS_GAME_BIZ.

    When the caller passes an explicit `--game` filter (`biz_filter` is not None),
    paused games are still queried so the user can manually check them.
    """
    if biz_filter is not None or not PAUSED_STATUS_GAME_BIZ:
        return roles, []
    active = []
    skipped = []
    for role in roles:
        if role.game_biz in PAUSED_STATUS_GAME_BIZ:
            skipped.append(role)
        else:
            active.append(role)
    return active, skipped


def _resolve_regions(source_desc: str, region: str | None) -> set[str]:
    """Resolve active server regions or exit on an invalid --region flag."""
    try:
        return CookieExtractor.resolve_configured_regions(source_desc, region)
    except ValueError as exc:
        console.print(f"[bold red]❌ {exc}[/bold red]")
        sys.exit(1)


def _resolve_session(cookie: str | None):
    """Resolve session credentials (for game-record / status) or exit with a helpful message."""
    resolved_cookie, device_id, device_fp, source_desc = (
        CookieExtractor.resolve_best_session(cookie)
    )
    if not resolved_cookie:
        console.print("[bold red]❌ No miHoYo cookie or session detected![/bold red]")
        console.print("[yellow]Please log in first:[/yellow]")
        console.print(
            "  1. Run [cyan]uv run main.py login[/cyan] to open a browser and log in via CDP"
        )
        console.print(
            '  2. Or provide a cookie: [cyan]uv run main.py status --cookie "ltoken_v2=...; ltuid_v2=..."[/cyan]'
        )
        sys.exit(1)
    return resolved_cookie, device_id, device_fp, source_desc


def _resolve_checkin_session(cookie: str | None):
    """Resolve a *valid* BBS session for luna check-in, auto re-login via CDP if stale.

    The luna sign-in endpoint needs the miyoushe BBS session (CDP login), not
    Starward's game-record tokens. Priority: explicit --cookie, then .env /
    config / Starward / browser sources. If nothing valid is found, a CDP login
    is triggered and the fresh session is saved back to .env.
    """
    # Explicit CLI cookie: use as-is (never auto re-login).
    if cookie and cookie.strip():
        return cookie.strip(), "", "", "CLI Argument (--cookie)"

    resolved_cookie, device_id, device_fp, source_desc = (
        CookieExtractor.resolve_checkin_session(None)
    )

    if resolved_cookie and auth.validate_session(resolved_cookie, device_id, device_fp):
        return resolved_cookie, device_id, device_fp, source_desc

    console.print(
        "[yellow]🔑 BBS session 缺失或已失效，正在通过 Ego Lite / CDP 浏览器重新登录米游社...[/yellow]"
    )
    try:
        # Prefer Ego Lite, then fall back to the user's already-running CDP browser.
        bbs_cookie, bbs_device_id, bbs_device_fp = auth.login(timeout=300)
    except Exception as exc:
        console.print(f"[bold red]❌ 登录失败: {exc}[/bold red]")
        sys.exit(1)

    CookieExtractor.write_env_file(
        {
            BBS_ENV_KEYS["cookie"]: bbs_cookie,
            BBS_ENV_KEYS["device_id"]: bbs_device_id or "",
            BBS_ENV_KEYS["device_fp"]: bbs_device_fp or "",
        }
    )
    console.print("[green]✅ 已重新登录并保存最新 BBS session 到 .env。[/green]")
    return bbs_cookie, bbs_device_id or "", bbs_device_fp or "", "CDP login (refreshed)"


def _verify_and_retry(client: MiHoYoClient, role) -> dict | None:
    """Clear per-game risk control (retcode 1034/10041) and retry the note.

    Runs the createVerification geetest flow (opens a browser for the user
    to solve the slider), then retries the note request with the challenge
    context headers. Returns the note data dict, or None on failure.
    """
    try:
        challenge = record_verify.verify_and_get_challenge(
            client.cookie,
            client.device_id,
            client.device_fp,
            role.game_biz,
            notify=lambda msg: console.print(f"[yellow]⚠️ {msg}[/yellow]"),
        )
    except record_verify.VerifyError as exc:
        console.print(f"[bold red]❌ 验证流程失败: {exc}[/bold red]")
        return None
    if not challenge:
        console.print(
            "[bold red]❌ 验证未完成（超时未收到滑块结果），跳过该游戏。[/bold red]"
        )
        return None
    console.print("[green]✅ 验证通过，正在重试查询...[/green]")
    extra = record_verify.challenge_retry_headers(role.game_biz, challenge)
    for attempt_headers in (extra, None):
        try:
            return client.get_role_daily_note(role, extra_headers=attempt_headers)
        except miHoYoApiException as ex:
            # A wrong per-game challenge context can re-trigger the block; if the
            # verification already cleared the risk, a plain retry may pass.
            if (
                attempt_headers is not None
                and ex.retcode in record_verify.RISK_RETCODES
            ):
                continue
            console.print(
                f"[bold red]❌ 重试仍被拦截: [{ex.retcode}] {ex.message or 'unknown'}[/bold red]"
            )
            return None
    return None


@app.default
@app.command
def status(
    cookie: Annotated[
        str | None,
        cyclopts.Parameter(
            name=["--cookie", "-c"], help="Explicit miHoYo cookie string"
        ),
    ] = None,
    game: Annotated[
        str | None,
        cyclopts.Parameter(
            name=["--game", "-g"], help="Filter by game: genshin, starrail, zzz"
        ),
    ] = None,
    raw_json: Annotated[
        bool, cyclopts.Parameter(name=["--json", "-j"], help="Output results as JSON")
    ] = False,
    sequential: Annotated[
        bool,
        cyclopts.Parameter(
            name=["--sequential"], help="Fetch games one by one instead of concurrently"
        ),
    ] = False,
    region: Annotated[
        str | None,
        cyclopts.Parameter(
            name=["--region", "-r"],
            help="Filter by server region: cn, global, all, or auto (default)",
        ),
    ] = None,
):
    """Query stamina, daily commissions, and timers for all bound miHoYo game roles.

    All roles are fetched concurrently by default (mirroring Starward's own
    parallel game-record queries); pass --sequential to restore the old
    one-by-one behavior.
    """
    resolved_cookie, device_id, device_fp, source_desc = _resolve_session(cookie)
    regions = _resolve_regions(source_desc, region)

    if not raw_json:
        console.print(f"[dim]🔑 Authenticated via: {source_desc}[/dim]")

    device_info = CookieExtractor.resolve_starward_device_info(source_desc)
    client = MiHoYoClient(
        cookie=resolved_cookie,
        device_id=device_id,
        device_fp=device_fp,
        device_info=device_info,
    )
    biz_filter = _parse_game_filter(game)

    try:
        roles = client.get_game_roles(biz_filter, regions=regions)
    except Exception as e:
        console.print(f"[bold red]❌ Failed to fetch game roles: {e}[/bold red]")
        sys.exit(1)

    if not roles:
        console.print(
            "[bold yellow]⚠️ No active game roles found for this session or session is expired.[/bold yellow]"
        )
        console.print(
            "[dim]Please ensure you are logged in to the Hoyo/Miyoushe account and your cookie is up-to-date.[/dim]"
        )
        sys.exit(0)

    roles, skipped_roles = _filter_paused_status_roles(roles, biz_filter)
    if skipped_roles and not raw_json:
        skipped_names = ", ".join(r.game_display_name for r in skipped_roles)
        console.print(
            f"[dim]⏸️  Skipping paused game(s) for status: {skipped_names} (use --game zzz to force query)[/dim]"
        )
    if not roles:
        if raw_json:
            print("[]")
        sys.exit(0)

    # Fetch all notes concurrently (default). Each call builds its own
    # httpx.Client, so the facade is safe to share across threads. Results are
    # collected per-role so output order matches the role list regardless of
    # completion order.
    started = time.monotonic()
    notes: list[dict | None] = [None] * len(roles)
    errors: list[Exception | None] = [None] * len(roles)
    if sequential or len(roles) == 1:
        for idx, role in enumerate(roles):
            try:
                notes[idx] = client.get_role_daily_note(role)
            except Exception as ex:
                errors[idx] = ex
    else:
        with ThreadPoolExecutor(
            max_workers=len(roles), thread_name_prefix="mhy-note"
        ) as pool:
            futures = {
                pool.submit(client.get_role_daily_note, role): idx
                for idx, role in enumerate(roles)
            }
            for fut in as_completed(futures):
                idx = futures[fut]
                try:
                    notes[idx] = fut.result()
                except Exception as ex:
                    errors[idx] = ex
    elapsed = time.monotonic() - started

    all_data = []
    risk_retries: list[tuple[int, miHoYoApiException]] = []
    for idx, role in enumerate(roles):
        note_data = notes[idx]
        ex = errors[idx]
        if note_data is not None:
            if raw_json:
                all_data.append(
                    {
                        "role": role.model_dump(),
                        "daily_note": note_data,
                    }
                )
            else:
                render_role_status(console, role, note_data)
            continue
        if (
            isinstance(ex, miHoYoApiException)
            and ex.retcode in record_verify.RISK_RETCODES
            and not raw_json
        ):
            # Defer the geetest retry so risk-control games are handled one at
            # a time (the verify flow opens a browser tab).
            risk_retries.append((idx, ex))
            continue
        if raw_json:
            all_data.append(
                {
                    "role": role.model_dump(),
                    "error": str(ex),
                }
            )
        elif isinstance(ex, miHoYoApiException):
            console.print(
                f"[bold red]❌ [{role.game_display_name} - {role.nickname}] API Error: [{ex.retcode}] {ex.message or 'unknown'}[/bold red]"
            )
        else:
            console.print(
                f"[bold red]❌ [{role.game_display_name} - {role.nickname}] Query Failed: {ex}[/bold red]"
            )

    # Per-game risk control: solve the geetest once per failed game and retry,
    # serially, in role order.
    for idx, ex in risk_retries:
        role = roles[idx]
        console.print(
            f"[yellow]⚠️ [{role.game_display_name} - {role.nickname}] triggered risk control [{ex.retcode}], running verification...[/yellow]"
        )
        note_data = _verify_and_retry(client, role)
        if note_data is not None:
            render_role_status(console, role, note_data)
        else:
            console.print(
                f"[bold red]❌ [{role.game_display_name} - {role.nickname}] API Error: [{ex.retcode}] {ex.message or 'unknown'}[/bold red]"
            )

    if not raw_json:
        mode = "sequential" if (sequential or len(roles) == 1) else "parallel"
        console.print(
            f"[dim]⏱️  {len(roles)} role(s) fetched in {elapsed:.2f}s ({mode})[/dim]"
        )

    if raw_json:
        print(json.dumps(all_data, indent=2, ensure_ascii=False))


@app.command
def roles(
    cookie: Annotated[
        str | None,
        cyclopts.Parameter(
            name=["--cookie", "-c"], help="Explicit miHoYo cookie string"
        ),
    ] = None,
    region: Annotated[
        str | None,
        cyclopts.Parameter(
            name=["--region", "-r"],
            help="Filter by server region: cn, global, all, or auto (default)",
        ),
    ] = None,
):
    """List all bound miHoYo game roles."""
    resolved_cookie, device_id, device_fp, source_desc = _resolve_session(cookie)
    regions = _resolve_regions(source_desc, region)

    console.print(f"[dim]🔑 Authenticated via: {source_desc}[/dim]")
    device_info = CookieExtractor.resolve_starward_device_info(source_desc)
    client = MiHoYoClient(
        cookie=resolved_cookie,
        device_id=device_id,
        device_fp=device_fp,
        device_info=device_info,
    )
    roles_list = client.get_game_roles(regions=regions)

    if not roles_list:
        console.print("[yellow]No roles found.[/yellow]")
        return

    console.print(f"[bold green]Found {len(roles_list)} bound roles:[/bold green]")
    for r in roles_list:
        console.print(
            f"  • [cyan]{r.game_display_name}[/cyan] | Nickname: [yellow]{r.nickname}[/yellow] | UID: {r.game_uid} | Lv.{r.level} | Server: {r.region}"
        )


@app.command
def save_cookie(
    cookie: Annotated[str, cyclopts.Parameter(help="The miHoYo cookie string to save")],
):
    """Save a miHoYo cookie string permanently for future queries."""
    CookieExtractor.save_cookie(cookie)
    console.print(
        "[bold green]✅ Cookie saved successfully to config directory.[/bold green]"
    )


@app.command
def sources():
    """Inspect detected local cookie sources and browser sessions."""
    sessions = CookieExtractor.extract_from_all_local_sources()
    console.print("[bold]🔍 Scanning local launcher & browser sessions:[/bold]")
    if not sessions:
        console.print("[dim]No local sessions found with miHoYo cookies.[/dim]")
    for source_name, cookies in sessions.items():
        keys = list(cookies.keys())
        console.print(
            f"  • [cyan]{source_name}[/cyan]: {len(cookies)} cookies found ({', '.join(keys[:6])}{'...' if len(keys) > 6 else ''})"
        )


@app.command
def login(
    force: Annotated[
        bool,
        cyclopts.Parameter(
            name=["--force", "-f"],
            help="Force a fresh login even if a valid session exists",
        ),
    ] = False,
    timeout: Annotated[
        int,
        cyclopts.Parameter(
            name=["--timeout", "-t"], help="Seconds to wait for manual login"
        ),
    ] = 300,
    launch: Annotated[
        bool,
        cyclopts.Parameter(
            name=["--launch"],
            help="Start a fresh dedicated browser instance (default: connect to an existing CDP browser)",
        ),
    ] = False,
    port: Annotated[
        int | None,
        cyclopts.Parameter(
            name=["--port"],
            help="CDP port to connect to (default: auto-discover from DevToolsActivePort; MYS_CDP_PORT/CDP_PORT env; legacy scan 9222+)",
        ),
    ] = None,
):
    """Open miyoushe in Ego Lite (preferred) or a CDP browser for manual login and save the session.

    By default connects to Ego Lite when running, else an already-running
    CDP-capable browser (the DevToolsActivePort file in Chrome's user-data
    directory, or --remote-debugging-port=9222); pass --launch to start a new one.
    """
    mode = "新建浏览器实例" if launch else "优先 Ego Lite / 回退已有 CDP 浏览器"
    console.print(
        f"[cyan]🌐 正在打开浏览器（{mode}），请在窗口中手动登录米游社...[/cyan]"
    )
    if not launch:
        console.print(
            "[dim]若使用 Chrome CDP 且弹出远程调试权限确认框，请点击「允许」，首次连接最多等待约 60 秒。[/dim]"
        )
    console.print("[dim]登录完成后脚本会自动捕获 Cookie 并保存。[/dim]")
    try:
        cookie, device_id, device_fp = auth.login(
            force=force, timeout=timeout, launch=launch, port=port
        )
        console.print(
            f"[bold green]✅ 登录成功，会话已保存到 {auth.CONFIG_FILE}[/bold green]"
        )
        console.print(
            f"[dim]device_id: {device_id[:8]}... | device_fp: {(device_fp or '')[:16]}...[/dim]"
        )
        if not auth.validate_session(cookie, device_id, device_fp):
            console.print(
                "[yellow]⚠️ 会话探测失败，Cookie 可能不完整。如后续签到/便签报错，请重跑 login。[/yellow]"
            )
    except TimeoutError as exc:
        console.print(f"[bold red]❌ {exc}[/bold red]")
        sys.exit(1)
    except Exception as exc:
        console.print(f"[bold red]❌ 登录失败: {exc}[/bold red]")
        sys.exit(1)


@app.command
def checkin(
    cookie: Annotated[
        str | None,
        cyclopts.Parameter(
            name=["--cookie", "-c"], help="Explicit miHoYo cookie string"
        ),
    ] = None,
    game: Annotated[
        str | None,
        cyclopts.Parameter(
            name=["--game", "-g"],
            help="Check in one game only: genshin, starrail, zzz, bh3",
        ),
    ] = None,
    skip_verify: Annotated[
        bool,
        cyclopts.Parameter(
            name=["--skip-verify"], help="Do not open the manual captcha browser"
        ),
    ] = False,
    raw_json: Annotated[
        bool, cyclopts.Parameter(name=["--json", "-j"], help="Output results as JSON")
    ] = False,
    region: Annotated[
        str | None,
        cyclopts.Parameter(
            name=["--region", "-r"],
            help="Filter by server region: cn, global, all, or auto (default)",
        ),
    ] = None,
):
    """Run daily check-in for all bound CN games (Genshin, Star Rail, ZZZ, BH3)."""
    resolved_cookie, device_id, device_fp, source_desc = _resolve_checkin_session(
        cookie
    )
    regions = _resolve_regions(source_desc, region)
    if not raw_json:
        console.print(f"[dim]🔑 Authenticated via: {source_desc}[/dim]")

    device_info = CookieExtractor.resolve_starward_device_info(source_desc)
    client = MiHoYoClient(
        cookie=resolved_cookie,
        device_id=device_id,
        device_fp=device_fp,
        device_info=device_info,
    )
    game_filter = _parse_game_filter(game)

    try:
        results = checkin_mod.checkin_games(
            client,
            resolved_cookie,
            device_id,
            game_filter=game_filter,
            allow_manual_verify=not skip_verify,
            regions=regions,
        )
    except Exception as exc:
        console.print(f"[bold red]❌ Check-in failed: {exc}[/bold red]")
        sys.exit(1)

    if raw_json:
        print(json.dumps(results, indent=2, ensure_ascii=False))
    else:
        render_checkin_results(console, results)


@app.command
def verify(
    gt: Annotated[
        str,
        cyclopts.Parameter(
            name=["--gt"], help="Geetest gt (from the verify-needed report)"
        ),
    ],
    challenge: Annotated[
        str,
        cyclopts.Parameter(
            name=["--challenge"],
            help="Geetest challenge (from the verify-needed report)",
        ),
    ],
    validate: Annotated[
        str | None,
        cyclopts.Parameter(
            name=["--validate"], help="Validate code already solved (skips browser)"
        ),
    ] = None,
):
    """Complete a manual geetest verification and print the retry headers.

    Use when a check-in was marked '需人工验证'. The gt/challenge are printed by
    the check-in report; open the verification page in a browser, solve it, then
    either pass --validate or let this command open the page for you.
    """
    try:
        vh = checkin_mod.manual_verify(gt, challenge, validate=validate)
    except Exception as exc:
        console.print(f"[bold red]❌ Verification failed: {exc}[/bold red]")
        sys.exit(1)
    if not vh:
        console.print(
            "[bold red]❌ 验证未完成，请确认 gt/challenge 正确并在浏览器中完成验证。[/bold red]"
        )
        sys.exit(1)
    console.print(
        "[bold green]✅ 验证成功！重跑 `mihoyo-status checkin` 即可完成签到。[/bold green]"
    )
    console.print("[dim]验证头已生成（下次 checkin 自动复用）:[/dim]")
    for k, v in vh.items():
        console.print(f"  [dim]{k}: {v[:24]}...[/dim]")


@app.command
def cookie_info():
    """Show the current saved session status (source, expiry probe)."""
    resolved_cookie, device_id, device_fp, source_desc = _resolve_session(None)
    ok = auth.validate_session(resolved_cookie, device_id, device_fp)
    state = "[bold green]✅ 有效[/bold green]" if ok else "[bold red]❌ 失效[/bold red]"
    console.print(f"来源: [cyan]{source_desc}[/cyan]")
    console.print(f"Cookie 有效性: {state}")
    console.print(f"device_id: {device_id or '-'}")
    console.print(f"device_fp: {(device_fp or '-')[:24]}")
    if not ok:
        console.print("[yellow]请运行 `uv run main.py login` 重新登录。[/yellow]")


def main():
    app()


if __name__ == "__main__":
    main()
