---
name: mihoyo-status
description: >
  Fetch real-time stamina, energy, daily commissions/tasks, expedition progress,
  and recovery countdowns for miHoYo/HoYoverse games (Genshin Impact, Honkai: Star Rail,
  Zenless Zone Zero, Honkai Impact 3rd). Also performs automatic daily check-in
  (event/luna sign) for the four CN games. Logs in through Ego Lite (preferred)
  or a CDP browser (manual miyoushe login) to capture a complete,
  risk-control-friendly session.
license: MIT
version: "1.2.0"
---

# miHoYo Status

A CLI skill for fetching live game status, stamina/resin/energy levels, full-recovery timestamps, and daily check-in for miHoYo games (Genshin Impact, Honkai: Star Rail, Zenless Zone Zero, Honkai Impact 3rd).

Inspired by the open-source **Starward** launcher and **nonebot-plugin-mystool**, this tool retrieves session cookies via a **CDP browser login** (or local launcher databases / environment variables / user configs), and queries official miHoYo/HoYoLAB APIs with dynamic secret (DS) generation.

## Quick Usage

### 1. Daily Check-in (games)

```powershell
cd C:\Users\techs\Desktop\an-workspace\some-skills\skills\mihoyo-status\scripts
uv run main.py checkin
```

The check-in flow uses the miyoushe **BBS session** (saved in the skill-root
`.env` under `MIHOYO_BBS_COOKIE` / `MIHOYO_BBS_DEVICE_ID` / `MIHOYO_BBS_DEVICE_FP`).
If that session is missing or expired, the tool uses **Ego Lite** (preferred
when running) or reuses your already-running CDP browser to log in, then saves
the fresh session back to `.env` (exiting with an error if neither browser is
available).

Useful options:

```powershell
uv run main.py checkin --game genshin     # single game only
uv run main.py checkin --skip-verify      # never open the manual captcha browser
uv run main.py checkin --json             # machine-readable result output
```

```powershell
# Single game
uv run main.py checkin --game genshin
uv run main.py checkin --game starrail
uv run main.py checkin --game zzz
uv run main.py checkin --game bh3
```

Each game is only signed once per day (checked via `luna/info` first). Random
2-8s pacing is applied between games.

### 2. View All Games Status (DailyNote)

```powershell
uv run main.py status                        # all games, fetched concurrently
uv run main.py status --sequential           # one-by-one fetch (old behavior)
uv run main.py status --game genshin
uv run main.py status --game starrail
uv run main.py status --game zzz
```

All bound roles are queried **concurrently** by default (mirroring Starward's
own parallel game-record queries), so four games finish in roughly one
request's time; a summary line reports the elapsed time and fetch mode. Pass
`--sequential` to restore the old one-by-one behavior.

The status / daily-note flow always reads the **Starward database** directly
(game-record session + Starward 0.19+ `AndroidDeviceInfo` profile: device id,
fingerprint, model/OS headers, and dynamic User-Agent), so it never uses a
stale snapshot. No login is required as long as Starward is installed and
logged in.

### 3. Log in / refresh the BBS session manually (optional)

```powershell
uv run main.py login            # connect to Ego Lite (preferred) or an existing CDP browser
uv run main.py login --launch   # start a dedicated Chrome/Edge instance instead
```

By default `login` prefers **Ego Lite** (via `ego-browser nodejs`) when
installed and running, and otherwise attaches to an **already-running**
CDP-capable browser (exiting with an error if neither is available). The CDP
endpoint is auto-discovered from the `DevToolsActivePort` file Chrome writes
into its user-data directory (line 1 = dynamic port; line 2 = the secret
browser WebSocket path used by Chrome 136+, where HTTP `/json` discovery is
disabled). Override the profile with `MYS_CHROME_USER_DATA_DIR` /
`CHROME_USER_DATA_DIR`, force a port with `MYS_CDP_PORT` / `CDP_PORT` env or
`--port` (legacy fallback scans 9222-9231); pass `--launch` to start a fresh
dedicated browser window. After you log in manually it captures the full
cookie set and device fingerprint. This is normally triggered automatically by
`checkin` when its session expires; run it manually only if you want to
pre-warm the session.

On Chrome 136+ the first connection to the dynamically discovered endpoint
may make Chrome show a remote-debugging confirmation dialog; click "Allow"
(the handshake waits up to 60s). The approval persists for the browser
session.

### 4. Other Commands

```powershell
uv run main.py roles          # List bound game roles
uv run main.py cookie-info    # Show saved session status (validity probe)
uv run main.py sources        # Inspect local browser/launcher cookie sources
uv run main.py save-cookie "ltoken_v2=...; ltuid_v2=..."   # manual cookie (merges into config)
uv run main.py verify --gt <gt> --challenge <challenge>    # retry a check-in that needed manual captcha
```

`status`, `checkin`, and `roles` also accept `--region cn|global|all|auto`
(default `auto`, or `MIHOYO_REGION` in `.env` / environment). When `auto` is
used, only the configured region(s) are queried — e.g. a CN-only BBS `.env` or
CN-only Starward database skips Global endpoints completely without triggering
`-100` warnings.

`status` and `checkin` also accept `--game genshin|starrail|zzz|bh3` (exact
aliases only) and `--cookie "..."`; `status` additionally supports `--json`.

### 5. Manual Captcha (geetest / risk control)

When the daily-note API returns `retcode 1034` (Genshin) or `10041` (ZZZ) — per-game
risk control — the tool automatically runs the createVerification/verifyVerification
flow (gsuid_core style):

1. opens the local geetest page in a browser tab (slider for the user to solve);
2. submits the solved result to clear the risk state;
3. retries the note request with the `x-rpc-challenge` / `x-rpc-challenge_game` /
   `x-rpc-page` / `x-rpc-tool-verison` challenge-context headers.

For check-in, when the sign API returns `risk_code != 0`, the same geetest page
opens and the validate is captured automatically for the retry.

## Session Resolution Priority

`status` and `checkin` resolve from _different_ sources on purpose:

**`status` (game-record / daily note)** — always reads the **Starward database
directly** (never a snapshot), because its device fingerprint comes from a real
local login and is trusted by miHoYo's risk control. Priority:

1. **CLI Argument**: `--cookie "..."`
2. **Environment Variables**: `MIHOYO_COOKIE`, `MIYOUSHE_COOKIE`, `HOYOLAB_COOKIE`, or `STARWARD_COOKIE`
3. **Starward Database**: live game-record session (cookie + device id/fingerprint)
4. **Saved Config (CDP login)**: `~/.config/mihoyo-status/config.json`
5. **Local Launchers & Browsers**: Starward WebView2 / Chromium browser sessions

**`checkin` (luna sign-in)** — uses the miyoushe **BBS session** (the luna
endpoint rejects Starward's game-record tokens with `-100`). Priority:

1. **CLI Argument**: `--cookie "..."`
2. **`.env` file**: `MIHOYO_BBS_COOKIE` / `MIHOYO_BBS_DEVICE_ID` / `MIHOYO_BBS_DEVICE_FP` (refreshed by CDP login when stale)
3. **Environment Variables**: `MIHOYO_COOKIE`, `MIYOUSHE_COOKIE`, `HOYOLAB_COOKIE`, or `STARWARD_COOKIE`
4. **Saved Config (CDP login)**: `~/.config/mihoyo-status/config.json`
5. **Starward Database / Browsers**: fallback only

When `checkin` finds no valid BBS session, it reuses your already-running CDP
browser to log in and saves the fresh session back to `.env`.

## Supported Games & Metrics

| Game                            | Metrics Tracked                                                                                                                                                                          |
| ------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Genshin Impact** (`hk4e`)     | Original Resin (当前原粹树脂 / 200), Full Recovery Countdown, Daily Commissions, Resin Discounts (周本减半), Realm Currency (洞天宝钱), Parametric Transformer (参量质变仪), Expeditions |
| **Honkai: Star Rail** (`hkrpg`) | Trailblaze Power (开拓力 / 300), Reserve Power (后备开拓力), Daily Training Score, Echo of War (历战余响), Simulated/Divergent Universe, Assignments                                     |
| **Zenless Zone Zero** (`nap`)   | Battery Charge (电量 / 240), Recovery Timer, Daily Engagement, Coffee Status, Scratch Card, VHS Store Revenue, Hollow Zero Bounty                                                        |
| **Honkai Impact 3rd** (`bh3`)   | Stamina & Recovery Timers                                                                                                                                                                |

## Risk-Control Notes

- **Complete session**: CDP login captures the full cookie set (`stoken_v2`,
  `cookie_token`, `mid`, `login_ticket`, ...), which is the strongest mitigation
  against 5003/10041 risk control.
- **Device binding**: `getFp -> deviceLogin -> saveDevice` binds a device
  fingerprint to the account; the daily-note requests send `x-rpc-device_id` +
  `x-rpc-device_fp`.
- **Device fingerprint rotation**: the `device_id` never changes, but the
  fingerprint is rotated on Starward's own schedule — Starward refreshes its
  stored fp whenever it is older than 3 days (`HyperionDeviceFpLastUpdateTime`).
  This tool mirrors that rule: when reading the Starward database it reissues
  the fp via the same `getFp` endpoint if the stored one is stale. An
  unmigrated fp does not break immediately, but staying on the 3-day rotation
  keeps the request profile identical to Starward's and is the safer default.
- **DS signing**: correct salt per endpoint (iOS DS1 for luna sign/info, DS2
  query for daily note, SALT_BBS for verification).
- **Pacing**: random 2-8s between actions; each game signed at most once a day.
- **Account-level risk (5003/10041)**: cannot be bypassed by code. Complete the
  verification in the miyoushe app (我的 → 我的角色) or re-login, then re-run.
- **Per-game note risk (1034/10041)**: handled automatically via the
  createVerification geetest flow (see section 5). Verified working for Genshin
  (1034); ZZZ (10041) still needs its own challenge-game/page context values.
