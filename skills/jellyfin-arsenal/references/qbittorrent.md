# qBittorrent Download Client

> Part of the `jellyfin-arsenal` skill — stage ① (acquisition, download step).
> No dedicated script: the agent drives the qBittorrent WebUI API directly with
> `curl` / `httpx`, guided by this reference.

## Recommended Client: qBittorrent-Enhanced

Preferred client is **qBittorrent-Enhanced Edition**
([c0re100/qBittorrent-EnhancedEdition](https://github.com/c0re100/qBittorrent-EnhancedEdition))
— upstream qBittorrent plus anti-leech features aimed at the public-tracker
ecosystem this skill searches:

- Auto-ban offline-download clients (Xunlei, QQ Download, and similar leeches
  that never upload back).
- Ban unknown / suspicious clients from private-ish swarms.
- Skip validation for LAN addresses.

Its WebUI and API are identical to vanilla qBittorrent, so everything below
applies to both.

## Prerequisites (Local Install)

1. Install and run qBittorrent(-Enhanced) on this machine.
2. Enable the WebUI: `工具 (Tools)` → `选项 (Options)` → `Web 用户界面 (Web UI)`
   — check "Web 用户界面 (Web UI)" and set a username/password. Default port
   is `8080`; change it if something else occupies it.
3. Put `QB_URL`, `QB_USER`, `QB_PASS` into the arsenal `.env`. If the WebUI
   runs on the default port, `QB_URL=http://localhost:8080`.

All API paths are **native Windows paths** (e.g. `D:\Video\Downloads`) — used
as-is, no translation anywhere.

## API Control (WebUI API v2)

All requests go to `{QB_URL}/api/v2/...`. Authenticate first, then reuse the
`SID` cookie. Unauthenticated API calls return `Forbidden`.

### 1. Login

```bash
curl -s -c /tmp/qb.cookies -d "username=$QB_USER&password=$QB_PASS" \
  "$QB_URL/api/v2/auth/login"
# "Ok."                        -> success, SID cookie saved to /tmp/qb.cookies
# 401 Unauthorized / "Fails."  -> wrong credentials; stop and ask the user,
#                                 do not guess or retry repeatedly (qB bans
#                                 IPs after too many failed logins)
```

### 2. Sanity check

```bash
curl -s -b /tmp/qb.cookies "$QB_URL/api/v2/app/version"      # qBittorrent v5.x.x
curl -s -b /tmp/qb.cookies "$QB_URL/api/v2/transfer/info"    # {"dl_info_speed":...}
```

### 3. Add a magnet (the core action)

```bash
curl -s -b /tmp/qb.cookies \
  -d "urls=magnet:?xt=urn:btih:..." \
  -d "savepath=D:\Video\Downloads" \
  -d "category=jellyfin-inbox" \
  "$QB_URL/api/v2/torrents/add"
# "Ok." -> accepted; empty body with cookies present also means accepted
```

Key form fields:

| Field | Meaning |
| ----- | ------- |
| `urls` | One or more magnet/URL links, newline-separated. From stage ① `torrents.py magnet <rank>`. |
| `savepath` | Native Windows path, e.g. `D:\Video\Downloads`. Omit to use the default save path / category path. |
| `category` | Optional but recommended: keep agent-added downloads identifiable (e.g. `jellyfin-inbox`). |
| `autoTMM` | `true` to let qB manage the path via the category's save path. |
| `paused` | `true` to add stopped. |

Create the category once (idempotent):

```bash
curl -s -b /tmp/qb.cookies -d "category=jellyfin-inbox&savePath=D:\Video\Downloads" \
  "$QB_URL/api/v2/torrents/createCategory"
```

### 4. Monitor progress

```bash
curl -s -b /tmp/qb.cookies "$QB_URL/api/v2/torrents/info?category=jellyfin-inbox"
# -> JSON array: hash, name, state, progress (0..1), dlspeed, eta, save_path, ...
```

Useful `state` values: `downloading`, `stalledDL` (no seeds — report, do not
retry forever), `pausedUP` / `uploading` (finished and seeding).

### 5. Pause / resume / remove

```bash
curl -s -b /tmp/qb.cookies -d "hashes=<hash>" "$QB_URL/api/v2/torrents/pause"
curl -s -b /tmp/qb.cookies -d "hashes=<hash>" "$QB_URL/api/v2/torrents/resume"
curl -s -b /tmp/qb.cookies -d "hashes=<hash>" -d "deleteFiles=false" "$QB_URL/api/v2/torrents/delete"
#   deleteFiles=false keeps files on disk, removing only the torrent job —
#   always the default. Never pass deleteFiles=true without explicit user
#   confirmation; that permanently deletes downloaded data.
```

## Agent Behavior Rules

1. **Read `QB_URL`, `QB_USER`, `QB_PASS` from the arsenal `.env`** (or shell
   environment). If missing, ask the user — never brute-force credentials.
2. **Report the magnet source when adding** — which tracker/rank from stage ①,
   the chosen `savepath`, and the returned torrent name/hash.
3. **Never delete files via API** (`deleteFiles=true`) without explicit user
   confirmation, matching the skill-wide Rubbish-folder policy.
4. **Poll, don't spin**: check `torrents/info` at a reasonable interval; if a
   torrent sits in `stalledDL` for a long time, report it and let the user
   decide (pick another release via `torrents.py search`, or wait).
5. When the download completes, hand off to stage ② (`tmdb.py` + renaming) on
   the same path the torrent was saved to.

## Typical Integration Flow

```text
torrents.py search "<title>"  →  pick a result by seeders
torrents.py magnet <rank>     →  magnet link
qb API torrents/add           →  savepath=D:\Video\..., category=jellyfin-inbox
qb API torrents/info          →  poll until finished
stage ② on D:\Video\...       →  tmdb.py + rename + NFO
stage ③/④                     →  subtitles
```
