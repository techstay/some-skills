---
name: jellyfin-arsenal
description: >
  The Jellyfin media arsenal: a complete pipeline from acquisition to a polished
  Jellyfin library — (1) torrent search across 9 trackers with magnet resolution,
  (2) Jellyfin-compatible renaming of movies / TV shows / anime / specials /
  external subtitles and audio, (3) Chinese subtitle download from assrt and SubHD,
  (4) agent-native subtitle translation with Jellyfin formatting, (5) direct Jellyfin
  library management & remote control via REST API (scan, search, sessions, playback),
  (6) ebook search & download from Z-Library and Anna's Archive;
  downloads are driven through the local qBittorrent WebUI API. Use when the user
  wants to find a torrent or magnet link, download it, search or download ebooks from
  Z-Library or Anna's Archive, build or clean up a Jellyfin library, rename media files,
  find or translate Chinese subtitles, or directly inspect and control the Jellyfin server.
license: MIT
version: "2.4.0"
---

# Jellyfin Arsenal

A media pipeline skill: **find → download → ingest → subtitle → manage & control**. All stages share one
directory, one `.env`, and one `output/` folder. Read the stage's reference
under [`references/`](references/) before running it.

## Stages

| #   | Stage             | Script (`scripts/`)     | Reference                                                 | What it does                                                                                                                                                                                                 |
| --- | ----------------- | ----------------------- | --------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 1   | Acquisition       | `torrents.py`           | [torrent-search.md](references/torrent-search.md)         | Search 9 trackers (ThePirateBay, 1337x, Nyaa, YTS, EZTV, FitGirl, SubsPlease, BitTorrented, UIndex), rank by seeders, resolve magnet links; `anime` mode searches AnimeGarden / AniBT for whole-series packs |
| 1b  | Download client   | — (agent-driven API)    | [qbittorrent.md](references/qbittorrent.md)               | Control the local qBittorrent (Enhanced Edition recommended) via its WebUI API: add magnets, monitor progress, pause/resume                                                                                  |
| 2   | Library ingest    | `tmdb.py`               | [jellyfin-renaming.md](references/jellyfin-renaming.md)   | TMDB metadata lookup, NFO + poster generation for movies and TV shows, and Jellyfin-compatible renaming rules                                                                                                |
| 3   | Subtitles         | `subtitle_search.py`    | [subtitle-search.md](references/subtitle-search.md)       | Search and download Chinese subtitles from assrt.net (official API) and SubHD (Ego Lite / CDP fallback)                                                                                                      |
| 4   | Subtitles         | `subtitle_translate.py` | [subtitle-translate.md](references/subtitle-translate.md) | Agent-native subtitle translation with chunking, glossary accumulation, cue verification, and millisecond-accurate Jellyfin re-assembly                                                                      |
| 5   | Library & Control | `jellyfin.py`           | [jellyfin-api.md](references/jellyfin-api.md)             | Direct Jellyfin REST API interaction: list virtual libraries, trigger scans, search items, inspect active sessions, and remotely control client playback or pop up messages                                  |
| 6   | Ebooks            | `ebooks.py`             | [ebooks.md](references/ebooks.md)                         | Search and download ebooks from Z-Library (EAPI) and Anna's Archive (HTML search + member fast-download API), saving to `JELLYFIN_DIR_BOOKS` or `output/ebooks/`                                               |

## Typical Flow

```powershell
cd skills/jellyfin-arsenal/scripts
uv run torrents.py search "<title>"     # find a release, resolve the magnet
# add the magnet via the qBittorrent WebUI API — see references/qbittorrent.md
uv run tmdb.py search "<title>"         # confirm title/year/id, then rename per stage-② rules
uv run tmdb.py tv <tmdb-id> "<show dir>"  # optional: generate NFOs + posters
uv run subtitle_search.py search "<title>"   # fetch Chinese subtitles
uv run subtitle_translate.py export ...  # (optional) translate to Chinese
uv run jellyfin.py scan -n "动画"        # trigger Jellyfin refresh for the new media
uv run jellyfin.py search "<title>"      # verify the item is indexed in Jellyfin
uv run ebooks.py search "<book title>"   # search Z-Library & Anna's Archive
uv run ebooks.py download 1              # download ebook #1 to JELLYFIN_DIR_BOOKS / output/ebooks
```

## Configuration

One `.env` at the skill root covers every stage (see [`.env.example`](.env.example)):

- `JELLYFIN_URL`: Base URL of the Jellyfin server (default `http://localhost:8096`).
- `JELLYFIN_API_KEY`: Jellyfin API Key (generated in **Dashboard** -> **API Keys**).
- `JELLYFIN_DIR_MOVIES`: Ingest destination for movies (default `E:\电影`).
- `JELLYFIN_DIR_ANIME`: Ingest destination for anime (default `E:\动漫`).
- `JELLYFIN_DIR_SHOWS`: Ingest destination for TV series (default `E:\影视剧`).
- `JELLYFIN_DIR_MUSIC`: Ingest destination for music (default `E:\Music\我的歌曲`).
- `JELLYFIN_DIR_BOOKS`: Target folder for downloaded ebooks (defaults to `output/ebooks` in `ebooks.py`, or `E:\电子书` in `jellyfin.py destinations`).
- `TMDB_API_KEY`: TMDB API Read Access Token.
- `ASSRT_TOKEN`: assrt.net API token.
- `SUBHD_BASE_URL`: (Optional) custom domain for SubHD.
- `EXCLUDE_SOURCES`: Comma-separated trackers to skip.
- `QB_URL`, `QB_USER`, `QB_PASS`: qBittorrent WebUI settings.
- `ZLIB_BASE_URL`, `ZLIB_REMIX_USERID`, `ZLIB_REMIX_USERKEY`: Z-Library active domain and session credentials (`remix_userid` / `remix_userkey`).
- `ANNAS_BASE_URL`, `ANNAS_SECRET_KEY`: Anna's Archive active mirror domain and member Secret Key for fast downloads.

Scripts also load `.env` from the current directory, so cwd-specific overrides work.

> [!IMPORTANT]
> If `JELLYFIN_API_KEY` is not present, the agent should ask the user to provide their Jellyfin API Key (or help them generate one via Jellyfin Web UI: Dashboard -> Administration -> API Keys) so that the agent can interact with and manage the user's media library.

## Automated Post-Download Ingestion Workflow

When a download completes, follow [references/ingest-workflow.md](references/ingest-workflow.md):

1. **Identify category & destination**: Read `JELLYFIN_DIR_MOVIES`, `JELLYFIN_DIR_ANIME`, or `JELLYFIN_DIR_SHOWS` from `.env`.
2. **Metadata & rename**: Run `tmdb.py search` to confirm title/ID, rename per Jellyfin rules, and generate NFOs/posters with `tmdb.py movie/tv`.
3. **Subtitles check (Fansub First)**:
   - Check for existing embedded or sidecar Chinese subtitles.
   - **Always prioritize searching fansub Chinese subtitles first**: Even if foreign subtitles exist, search assrt.net / SubHD via `subtitle_search.py search "<Title>"`. Professional fansub groups provide superior translation quality, cultural localization, and typography.
   - **Fallback to translation**: Only if no Chinese subtitles exist online, translate the available foreign track with `subtitle_translate.py`.
4. **Move into destination**: Transfer the cleaned folder into the target folder on `E:\`.
5. **Trigger scan**: Run `uv run jellyfin.py scan -n "<库名>"` to immediately index the media in Jellyfin.

## Notes

- Stages run independently; enter the pipeline at any point.
- Downloads and cached results land in `output/` at the skill root.
- Scripts locate the skill root via `__file__`; the directory can be moved or symlinked freely.
