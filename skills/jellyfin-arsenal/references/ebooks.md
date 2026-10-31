# Ebook Search & Download (`scripts/ebooks.py`)

Search and download ebooks from **Z-Library** (via its internal EAPI) and **Anna's Archive** (via HTML search + member Fast Download JSON API `/dyn/api/fast_download.json`).

## 1. Sources & API Mechanisms

| Source | Search Mechanism | Download Mechanism | Auth Requirements |
| --- | --- | --- | --- |
| **Z-Library** | `POST /eapi/book/search` (JSON) | `GET /eapi/book/{id}/{hash}/file` -> `downloadLink` | `ZLIB_BASE_URL`, `ZLIB_REMIX_USERID`, `ZLIB_REMIX_USERKEY` |
| **Anna's Archive** | `GET /search` (HTML + comment-unwrapped `/md5/` cards) | `GET /dyn/api/fast_download.json` -> `download_url` | `ANNAS_BASE_URL` (search); `ANNAS_SECRET_KEY` (fast download) |

## 2. Obtaining Credentials & Configuring `.env`

All keys live in `.env` at the skill root (`jellyfin-arsenal/.env`).

### Z-Library (`ZLIB_*`)

Z-Library uses session tokens (`remix_userid` and `remix_userkey`) rather than a static developer key:

1. **Set `ZLIB_BASE_URL`**: Use your currently working personal domain or official mirror (e.g., `https://z-lib.gd`, `https://z-lib.sk`, or `https://1lib.sk` — check Z-Library's single-login portal or official community channels if a domain stops resolving).
2. **Option A — Browser Cookies**:
   - Log in to Z-Library in your browser.
   - Open DevTools (`F12`) -> **Application** -> **Cookies** -> select the Z-Library domain.
   - Copy `remix_userid` into `ZLIB_REMIX_USERID` and `remix_userkey` into `ZLIB_REMIX_USERKEY`.
   - If the domain sits behind DiamWall browser verification (HTTP `513`), also store the site's verified session cookies (especially `__Host-dw_session_v2`, `c_token`, `siteLanguage`, `bsrv`, `selectedSiteMode`) as a semicolon-separated string in `ZLIB_COOKIES`.
3. **Option B — CLI Login Helper**:
   ```powershell
   uv run scripts/ebooks.py zlib-login --base-url "https://your-working-domain" --email "you@example.com" --password "your_password"
   ```
   Paste the printed `ZLIB_REMIX_USERID` and `ZLIB_REMIX_USERKEY` into `.env`.

### Anna's Archive (`ANNAS_*`)

1. **Set `ANNAS_BASE_URL`**: Anna's Archive rotates domains frequently due to registrar actions (previous domains like `.org`, `.se`, `.li`, `.gs` have been suspended/retired). Check the official [Wikipedia entry for Anna's Archive](https://en.wikipedia.org/wiki/Anna%27s_Archive) or official community channels for the currently active domain (e.g., `.pk`, `.gd`, `.gl`, etc.), and set `ANNAS_BASE_URL=https://<active-domain>`.
2. **Set `ANNAS_SECRET_KEY`**:
   - Log in to your member account on Anna's Archive.
   - Open your Account / Profile settings and copy your **Secret Key** (available to donating/supporting members).
   - Put it in `.env` as `ANNAS_SECRET_KEY=<your_secret_key>`.

### Target Download Directory (`JELLYFIN_DIR_BOOKS`)

- Set `JELLYFIN_DIR_BOOKS` in `.env` to your Jellyfin Books library path or Kavita library folder (for example, `E:\电子书` or `C:\Users\techs\Desktop\电子书2`).
- If `JELLYFIN_DIR_BOOKS` is left blank, `ebooks.py` downloads into `output/ebooks/` inside the skill directory.
- You can always override the destination per command with `--out <dir>`.
- After downloading PDF or EPUB files, you can pair them with the standalone `kavita` skill (`ebook_meta.py`) to inspect or write `title`, `authors`, `calibre:series`, and `calibre:series_index` metadata before organizing them into series folders.

## 3. CLI Usage

Run from `jellyfin-arsenal/` (or `jellyfin-arsenal/scripts/`):

```powershell
# Check configured domains, masked credential status, and active download folder
uv run scripts/ebooks.py sources

# Check Z-Library daily quota and cached Anna's Archive fast-download quota
uv run scripts/ebooks.py quota

# Search across both sources (caches ranked results to output/last_ebooks.json)
uv run scripts/ebooks.py search "普林斯顿微积分读本"
uv run scripts/ebooks.py search "Dune" -s zlib -e epub -l english
uv run scripts/ebooks.py search "Designing Data-Intensive Applications" -s anna -e pdf -n 10

# Inspect metadata for result rank #1, or by direct ID
uv run scripts/ebooks.py info 1
uv run scripts/ebooks.py info zlib:115066162:e9f13b
uv run scripts/ebooks.py info anna:d41d8cd98f00b204e9800998ecf8427e

# Download by search rank #1 to JELLYFIN_DIR_BOOKS (or output/ebooks if unset)
uv run scripts/ebooks.py download 1

# Download directly by ID, overriding output directory and filename
uv run scripts/ebooks.py download anna:d41d8cd98f00b204e9800998ecf8427e -o "E:\电子书" --filename "My Book.epub"
uv run scripts/ebooks.py download zlib:115066162:e9f13b -o "C:\Users\techs\Desktop\电子书2"

# Anna's Archive mirror/server selection (if default server 0 fails)
uv run scripts/ebooks.py download 2 --path-index 0 --domain-index 1
```

## 4. Troubleshooting

- **Domain unreachable / SSL or connection error**: Both sites rotate mirrors frequently. Update `ZLIB_BASE_URL` or `ANNAS_BASE_URL` in `.env` to a currently reachable domain, or set `HTTP_PROXY` / `HTTPS_PROXY` in your shell if your network requires a proxy.
- **Anti-bot / DDoS-Guard / Cloudflare challenge on Anna's Archive**: `ebooks.py` detects challenge pages and aborts cleanly rather than corrupting results or downloads. Switch `ANNAS_BASE_URL` to another active official mirror or check your proxy exit IP.
- **Z-Library daily quota reached (`allowDownload: false`)**: Free accounts have a daily download cap; run `uv run scripts/ebooks.py quota -s zlib` to see `downloads_today` vs `downloads_limit`, or fall back to Anna's Archive (`-s anna`).
- **Anna's Archive `fast_download` fails for a specific file**: Verify `ANNAS_SECRET_KEY` is valid and has remaining daily fast downloads (`quota`), or try passing `--domain-index 1` / `--path-index 1`.
