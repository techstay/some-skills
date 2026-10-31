# Ingest Workflow: Automated Media Organization & Ingestion

When media files finish downloading (e.g. from qBittorrent or manual downloads in `E:\BT下载\` or `output/`), the agent autonomously executes this complete pipeline to organize, rename, fetch subtitles, move into the library, and refresh Jellyfin.

---

## 1. Library Ingest Destinations

Read from `.env`:
- `JELLYFIN_DIR_MOVIES`: Default `E:\电影`
- `JELLYFIN_DIR_ANIME`: Default `E:\动漫`
- `JELLYFIN_DIR_SHOWS`: Default `E:\影视剧`
- `JELLYFIN_DIR_MUSIC`: Default `E:\Music\我的歌曲`

---

## 2. Standard Ingest Procedure

### Step 1: Detect & Select Destination
- Identify whether the download is a **Movie** (`JELLYFIN_DIR_MOVIES`), **Anime** (`JELLYFIN_DIR_ANIME`), or **TV Series** (`JELLYFIN_DIR_SHOWS`).
- If uncertain between anime and regular series, check whether it is Japanese animation / seasonal anime (defaults to `E:\动漫`).

### Step 2: TMDB Lookup & Jellyfin Renaming (Stage ②)
1. Run `uv run tmdb.py search "<Title>"` to fetch the canonical title, year, and TMDB ID.
2. Structure folders and filenames per Jellyfin standards:
   - **Movie**:
     ```
     E:\电影\<Movie Name> (<Year>) [tmdbid-<id>]\<Movie Name> (<Year>).<ext>
     ```
   - **TV / Anime**:
     ```
     E:\<动漫|影视剧>\<Series Name> (<Year>) [tmdbid-<id>]\Season 01\<Series Name> - S01E01 - <Episode Title>.<ext>
     ```
3. Run `uv run tmdb.py movie <id> "<dir>"` or `uv run tmdb.py tv <id> "<dir>"` to generate local `movie.nfo` / `tvshow.nfo` and download `poster.jpg` / `fanart.jpg`.

### Step 3: Subtitle Verification & Acquisition (Stage ③ & ④)

> [!IMPORTANT]
> **Fansub First (字幕组优先原则)**:
> 国内字幕组精心译制的中文字幕在信达雅、梗词本土化、时间轴校对和特效排版上质量极高。
> **即使下载的媒体已自带外文字幕（如英文/日文字幕），也必须先全网搜索现成的专业中文字幕**，严禁在未搜索的情况下直接跳到机器/AI翻译！

1. **Check Existing Chinese Subtitles**:
   - Check if the video already has embedded Chinese subtitles (track with language `chi`/`zho`/`zh`) or existing local sidecar files (`.zh.srt`, `.chs.srt`, `.cht.srt`, `.ass`).
   - If a valid Chinese subtitle already exists, skip to Step 4.

2. **Search Fansub Chinese Subtitles (Stage ③ - Highest Priority)**:
   - When Chinese subtitles are missing (even if foreign language subtitles are present):
   - Run `uv run subtitle_search.py search "<Title>" -s assrt` (or SubHD fallback).
   - Download the best-matched release and rename it following Jellyfin conventions:
     `<Video Basename>.zh-CN.default.<srt|ass>` (or `.zh-CN.<srt|ass>`).

3. **Fallback: AI Subtitle Translation (Stage ④ - Fallback Only)**:
   - **Only** if no Chinese subtitles can be found on any source after searching:
   - Extract/use the available foreign subtitle track, and run `uv run subtitle_translate.py` to translate it into a fluent, millisecond-accurate `.zh-CN.default.srt`.

### Step 4: Transfer to Library (Safe Move)
- Move the prepared media folder/files into the designated target directory (`E:\电影`, `E:\动漫`, or `E:\影视剧`).
- Because source `E:\BT下载` and target `E:\...` are on the same volume (`E:`), moves are atomic and instant. If across drives, follow the safe copy-and-verify procedure.

### Step 5: Trigger Jellyfin Refresh (Stage ⑤)
- Trigger Jellyfin to index the new item immediately:
  ```powershell
  uv run jellyfin.py scan -n "电影"    # or "动画", "电视剧"
  ```
- Verify through Jellyfin search or latest items:
  ```powershell
  uv run jellyfin.py latest -n "电影" --limit 1
  ```
