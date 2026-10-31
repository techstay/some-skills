# Subtitle Search

> Part of the `jellyfin-arsenal` skill — stage ③ (subtitling).
> Script: [`scripts/subtitle_search.py`](../scripts/subtitle_search.py).

Search and download Chinese subtitles from **assrt.net** (official API) and
**SubHD** (undocumented web API with Ego Lite / Chrome-CDP browser fallback).

## Commands

Run from `skills/jellyfin-arsenal/scripts/`:

```powershell
uv run subtitle_search.py search "<movie or series title>"
uv run subtitle_search.py search "<title>" --lang simplified    # simplified | traditional | english | bilingual
uv run subtitle_search.py search "<video filename>" --json
uv run subtitle_search.py detail <subtitle-id> [--source assrt|subhd]
uv run subtitle_search.py download <subtitle-id>                # archive goes to output/
uv run subtitle_search.py download <subtitle-id> --via browser  # replay through Ego Lite (preferred) or Chrome CDP (--via cdp alias)
uv run subtitle_search.py quota                                 # remaining assrt API quota
```

## Sources

| Source    | API                              | Notes                                                                                                                                                                                                    |
| --------- | -------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| assrt.net | Official JSON API                | Requires `ASSRT_TOKEN` (register at assrt.net, take the token from usercp.php). Quota: 5 requests/minute. Download URLs are one-time and expire.                                                         |
| SubHD     | Undocumented, reverse-engineered | No login required. Search is server-rendered HTML parsed with BeautifulSoup; download chain: `GET /a/{sid}` → `POST /api/sub/prepare-download` → `GET /down/{sid}` → `POST /api/sub/down` → CDN archive. |

## Configuration

Environment variables are read from the arsenal root `.env`:

| Variable         | Purpose                                                    |
| ---------------- | ---------------------------------------------------------- |
| `ASSRT_TOKEN`    | assrt.net API token (required for the assrt source).       |
| `SUBHD_BASE_URL` | Override the SubHD base URL if the default domain changes. |

## Known Pitfalls

- SubHD sits behind Cloudflare. Plain `httpx` with `http2=True` works for
  normal pages, but challenge pages need the `--via browser` (`--via cdp`)
  fallback: it prefers **Ego Lite** (`ego-browser nodejs`) when running, falls
  back to Playwright `connect_over_cdp` against Chrome/Edge, and exits with an
  error if neither browser is available.
- The CDP endpoint is auto-discovered from the `DevToolsActivePort` file in
  Chrome's user-data directory (dynamic port + secret browser WebSocket path
  on Chrome 136+, where HTTP `/json` discovery is disabled). Override the
  profile with `CHROME_USER_DATA_DIR`, or pass an explicit `--cdp-url`
  (`CDP_URL` / `CHROME_CDP_URL` / `SUBHD_CDP_URL` env also work); legacy
  fallback is `http://localhost:9222`.
- On Chrome 136+ the first connection to the dynamic endpoint may make Chrome
  show a remote-debugging confirmation dialog; click "Allow" (the handshake
  waits up to 60s). The approval persists for the browser session.
- Cloudflare injects a `challenge-platform` beacon into _every_ normal page —
  never use it as a challenge-page detector. Real challenges show
  `Just a moment` / `cf-chl`.
- Errors are reported verbatim with no silent retries (project convention).

Downloads land in `output/` by default (`-o` to override).
