---
name: steam
description: >
  Steam Web API CLI. Wraps the public Steam Web API into local commands so an
  agent can query Steam profiles, owned/recent games, achievements, game stats,
  news, current player counts, workshop items, and user review scores. Requires
  a free Steam Web API key for player-specific data; some public endpoints work
  without one. The `reviews` command needs no key at all.
license: MIT
version: "1.1.0"
---

# Steam Web API CLI

A local command-line wrapper around the [Steam Web API](https://developer.valvesoftware.com/wiki/Steam_Web_API). Query your Steam profile, library, achievements, game news, player counts, Workshop items, and user review scores — all from the terminal, with richly formatted output.

## Quick Reference

```bash
cd skills/steam/scripts

# One-time setup: save your API key and default SteamID
uv run steam.py config set --key <YOUR_API_KEY> --steamid <YOUR_STEAMID64>

# User reviews (no API key needed)
uv run steam.py reviews 9480
uv run steam.py reviews 9480 --language schinese
uv run steam.py reviews 9480 --json

# Profile & social
uv run steam.py profile
uv run steam.py friends
uv run steam.py level
uv run steam.py badges

# Library & playtime
uv run steam.py games --limit 10
uv run steam.py recent

# Achievements & stats (need appid)
uv run steam.py achievements 440
uv run steam.py stats 440

# Game info (no API key required for these)
uv run steam.py players 440
uv run steam.py news 440 --count 5
uv run steam.py global-achievements 440

# Workshop
uv run steam.py workshop 123456789
uv run steam.py collection 123456789
```

Get your free API key at <https://steamcommunity.com/dev/apikey> (any domain works for personal use).

---

## Setup

### API key

Most endpoints require a Steam Web API key. Resolve order (highest first):

1. `--key <KEY>` CLI flag
2. `STEAM_API_KEY` environment variable
3. `skills/steam/.env` file (`STEAM_API_KEY=...`)
4. Local config: `uv run steam.py config set --key <KEY>`

Public endpoints that work **without** a key: `news`, `players`, `global-achievements`, `up-to-date`, `servers`, `workshop`, `collection`, `server-info`. Everything else requires a key.

### Default SteamID

Player-centric commands accept a SteamID64 argument; if omitted, the configured default is used. Resolve order:

1. CLI positional argument
2. `STEAM_STEAMID` environment variable
3. `skills/steam/.env` file (`STEAM_STEAMID=...`)
4. Local config: `uv run steam.py config set --steamid <STEAMID64>`

To find your SteamID64, open your Steam Community profile page and look at the URL, or use `uv run steam.py resolve <your-vanity-name>`.

---

## Commands

All commands support the global `--key` option to override the configured API key.

### Profile & Social

| Command                                   | API Endpoint                                  | Description                                                                                                                             |
| ----------------------------------------- | --------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| `profile [steamid]`                       | `ISteamUser/GetPlayerSummaries/v2`            | Profile summary: name, status, visibility, last online, current game, location, etc. Pass a comma-separated list for multiple profiles. |
| `friends [steamid]`                       | `ISteamUser/GetFriendList/v1`                 | Friend list with relationship and friend-since date. `--relationship friend\|all`.                                                      |
| `bans <steamid...>`                       | `ISteamUser/GetPlayerBans/v1`                 | VAC, community, game, and economy ban status.                                                                                           |
| `groups [steamid]`                        | `ISteamUser/GetUserGroupList/v1`              | Groups the user belongs to.                                                                                                             |
| `level [steamid]`                         | `IPlayerService/GetSteamLevel/v1`             | Steam level.                                                                                                                            |
| `badges [steamid]`                        | `IPlayerService/GetBadges/v1`                 | Badge list plus XP / level summary.                                                                                                     |
| `badge-progress [steamid] --badgeid <id>` | `IPlayerService/GetCommunityBadgeProgress/v1` | Quest completion for a specific badge.                                                                                                  |
| `resolve <vanityurl>`                     | `ISteamUser/ResolveVanityURL/v1`              | Convert a vanity URL name to a SteamID64. `--url-type 1\|2\|3` (profile/group/official game group).                                     |

### Library & Playtime

| Command            | API Endpoint                               | Description                                                                                                   |
| ------------------ | ------------------------------------------ | ------------------------------------------------------------------------------------------------------------- |
| `games [steamid]`  | `IPlayerService/GetOwnedGames/v1`          | Owned games sorted by total playtime. `--include-free` includes played F2P games; `--limit N` trims the list. |
| `recent [steamid]` | `IPlayerService/GetRecentlyPlayedGames/v1` | Games played in the last 2 weeks. `--count N` limits API results; `--limit N` trims display.                  |

### Achievements & Stats

| Command                          | API Endpoint                                               | Description                                                                                            |
| -------------------------------- | ---------------------------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| `achievements <appid> [steamid]` | `ISteamUserStats/GetPlayerAchievements/v1`                 | A user's achievements for a game: unlocked status and unlock time. `--language <code>` (default `en`). |
| `stats <appid> [steamid]`        | `ISteamUserStats/GetUserStatsForGame/v2`                   | A user's numeric stats for a game. `--limit N` trims the list.                                         |
| `schema <appid>`                 | `ISteamUserStats/GetSchemaForGame/v2`                      | Game's achievement/stats definitions (names, descriptions, defaults). Requires key.                    |
| `global-achievements <appid>`    | `ISteamUserStats/GetGlobalAchievementPercentagesForApp/v2` | Global unlock percentage per achievement, sorted descending. No key needed.                            |

### Game Info (public)

| Command                        | API Endpoint                                   | Description                                                                                       |
| ------------------------------ | ---------------------------------------------- | ------------------------------------------------------------------------------------------------- |
| `players <appid>`              | `ISteamUserStats/GetNumberOfCurrentPlayers/v1` | Current in-game player count.                                                                     |
| `news <appid>`                 | `ISteamNews/GetNewsForApp/v2`                  | Latest news articles. `--count N`, `--maxlength N`, `--feeds <csv>`, `--tags <csv>`, `--limit N`. |
| `up-to-date <appid> <version>` | `ISteamApps/UpToDateCheck/v1`                  | Check if a game build version is current.                                                         |
| `servers <addr>`               | `ISteamApps/GetServersAtAddress/v1`            | List game servers at an IP or IP:queryport.                                                       |

### User Reviews (public, no API key)

`reviews` is **not** part of the Steam Web API, so it uses a fallback chain of
three sources and reports which one answered. No API key required.

| Command            | Sources tried (in order)                                                                                   | Description                                                                                     |
| ------------------ | ---------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------- |
| `reviews <appid>`  | `store.steampowered.com/appreviews` (JSON) → store page scrape → `steamspy.com/api.php`                     | Overall rating, positive %, total/recent counts, Steam score, Metacritic, price, release date.  |

Options:

| Option              | Description                                                                                                              |
| ------------------- | ------------------------------------------------------------------------------------------------------------------------ |
| `--language <code>` | `all` (default) or a Steam language code: `english`, `schinese`, `tchinese`, `russian`, `japanese`, `koreana`, `german`, `french`, `spanish`, `brazilian`, `polish`, `turkish`, `italian`, `portuguese`. |
| `--source <name>`   | `auto` (default), `api`, `store` or `steamspy`. Force a single source.                                                     |
| `--reviews N`       | Print N review texts. Only the `api` source returns text; other sources print a note instead.                             |
| `--json`            | Print the raw normalised dict as JSON.                                                                                    |

Notes:

- The `api` source (Valve's `appreviews` JSON) is **region-blocked in some
  networks** — it answers `302` to the store homepage instead of JSON. When
  that happens the command silently falls back to the store page.
- The `store` source reports counts **for the selected language**, and recent
  (30-day) numbers are always all-language, matching Steam's own page. It
  parses the page with **selectolax** (lexbor backend) and CSS selectors;
  lifetime counts come from schema.org microdata, which is the most stable
  part of the page.
- The `steamspy` source only provides lifetime positive/negative counts and
  tends to lag behind Steam's live figures.

```bash
uv run steam.py reviews 9480                      # auto fallback chain
uv run steam.py reviews 9480 --language schinese  # Chinese-language reviews
uv run steam.py reviews 9480 --source steamspy    # force SteamSpy
uv run steam.py reviews 9480 --json               # machine-readable output
```

### Workshop

| Command                   | API Endpoint                                     | Description                                          |
| ------------------------- | ------------------------------------------------ | ---------------------------------------------------- |
| `workshop <fileids...>`   | `ISteamRemoteStorage/GetPublishedFileDetails/v1` | Details for one or more Workshop published file IDs. |
| `collection <fileids...>` | `ISteamRemoteStorage/GetCollectionDetails/v1`    | Contents of one or more Workshop collections.        |

### Store

| Command                    | API Endpoint                             | Description                                          |
| -------------------------- | ---------------------------------------- | ---------------------------------------------------- |
| `followed [steamid]`       | `IStoreService/GetGamesFollowed/v1`      | AppIDs of games the user follows on the Steam Store. |
| `followed-count [steamid]` | `IStoreService/GetGamesFollowedCount/v1` | Count of followed games.                             |

### Utility

| Command       | API Endpoint                              | Description                                                |
| ------------- | ----------------------------------------- | ---------------------------------------------------------- |
| `server-info` | `ISteamWebAPIUtil/GetServerInfo/v1`       | Steam Web API server time.                                 |
| `api-list`    | `ISteamWebAPIUtil/GetSupportedAPIList/v1` | All interfaces/methods accessible with the configured key. |

### Config

| Command                              | Description                                                               |
| ------------------------------------ | ------------------------------------------------------------------------- |
| `config get`                         | Show the local config (API key masked).                                   |
| `config set --key <K> --steamid <S>` | Save the default API key and/or SteamID to `~/.config/steam/config.json`. |
| `config clear`                       | Remove the local config file.                                             |

---

## Key Rules

| Rule                             | Description                                                                                                                                                          |
| -------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| API key required for player data | Profile, friends, owned games, achievements, etc. need a key. Game info/news/workshop endpoints do not.                                                              |
| Privacy matters                  | `GetFriendList`, `GetOwnedGames`, `GetRecentlyPlayedGames`, and others return empty/401 for private or friends-only profiles unless the key belongs to that account. |
| SteamID64 format                 | All `steamid` arguments expect the 64-bit SteamID (e.g. `76561197960435530`), not the shorter SteamID or vanity name. Use `resolve` for vanity names.                |
| Timezone                         | Timestamps (last online, unlock time, etc.) are displayed in the **local** timezone.                                                                                 |
| Playtime                         | `playtime_2weeks` / `playtime_forever` are in **minutes**; the formatter renders them as `Xh YYm`.                                                                   |
| Error handling                   | API errors (non-200 responses, missing key, private profile) are reported to stderr with a non-zero exit code.                                                       |

---

## Dependencies

Managed automatically by `uv` via inline script metadata (no manual install needed):

- Python ≥ 3.11
- `httpx` — HTTP client
- `cyclopts` — CLI framework
- `rich` — formatted table output

**Run with uv (recommended):**

```bash
cd skills/steam/scripts
uv run steam.py --help
```

---

## Notes

| Note                         | Description                                                                                                                                                                                   |
| ---------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Base URL**                 | All requests go to `https://api.steampowered.com/{interface}/{method}/v{version}/` with `format=json`.                                                                                        |
| **Service interfaces**       | `ISteamRemoteStorage`, `IStoreService`, and `IPublishedFileService` use POST with an `input_json` form field; all others use GET with query params.                                           |
| **Config location**          | Local config is stored at `~/.config/steam/config.json`; `.env` is read from the skill root.                                                                                                  |
| **Rate limits**              | The Steam Web API has no officially published rate limits, but avoid hammering endpoints. Cache locally if polling frequently.                                                                |
| **Publisher-only endpoints** | `CheckAppOwnership`, `GetAppPriceInfo`, `GetPublisherAppOwnership`, and `GetSingleGamePlaytime` require a publisher API key bound to the specific app and are intentionally not exposed here. |
