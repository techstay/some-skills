<h1 align="center">🛠️ some-skills</h1>

<p align="center">
  <strong>English</strong> | <a href="README_zh.md">简体中文</a>
</p>

<p align="center">
  <img src="https://visitor-badge.laobi.icu/badge?page_id=techstay.some-skills&left_color=555&right_color=e74c3c&left_text=visitors" alt="Visitors" />
  <a href="https://github.com/techstay/some-skills/stargazers"><img src="https://img.shields.io/github/stars/techstay/some-skills?style=flat-square&logo=github&color=f59e0b" alt="GitHub Stars" /></a>
  <a href="https://github.com/techstay/some-skills/commits/main"><img src="https://img.shields.io/github/last-commit/techstay/some-skills?style=flat-square&logo=git&color=0ea5e9" alt="Last Commit" /></a>
  <a href="https://opensource.org/licenses/MIT"><img src="https://img.shields.io/badge/License-MIT-green?style=flat-square" alt="License: MIT" /></a>
  <img src="https://img.shields.io/badge/Skills-16%20Packed-8b5cf6?style=flat-square&logo=sparkles&logoColor=white" alt="16 Skills Packed" />
</p>

<p align="center">
  <a href="https://github.com/vercel-labs/skills"><img src="https://img.shields.io/badge/npx%20skills-40%2B%20AI%20Agents-111827?style=flat-square&logo=vercel&logoColor=white" alt="npx skills compatible" /></a>
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/Powered%20by-uv-DE5FE9?style=flat-square&logo=uv&logoColor=white" alt="Powered by uv" />
  <img src="https://img.shields.io/badge/Linted%20with-Ruff-D7FF64?style=flat-square&logo=ruff&logoColor=261230" alt="Linted with Ruff" />
  <img src="https://img.shields.io/badge/Batteries-Included-10b981?style=flat-square&logo=lightning&logoColor=white" alt="Batteries Included" />
  <img src="https://img.shields.io/badge/Fuel-Coffee%20%26%20Tokens-b45309?style=flat-square&logo=buymeacoffee&logoColor=white" alt="Fuel: Coffee & Tokens" />
  <img src="https://img.shields.io/badge/Made%20with-%E2%9D%A4-red?style=flat-square" alt="Made with love" />
</p>

A collection of useful skills for extending AI coding agent capabilities. Each skill packages domain knowledge, reference materials, and executable Python/`uv` scripts into a self-contained unit that agents can load on demand.

<!--Quote starts-->
<details>
<summary><b>💡 Daily Inspiration</b></summary>

<img src="https://quotes-github-readme.vercel.app/api?type=horizontal&theme=light" alt="Random Quote" />

</details>
<!--Quote ends-->

## 🚀 Installation

Skills in this repository can be installed to various AI coding agents (OpenCode, Claude Code, Cursor, Codex, and 40+ more) via the `npx skills` CLI tool.

### Quick Start

```bash
# Install all skills to project
npx skills add techstay/some-skills

# Install globally
npx skills add techstay/some-skills -g

# Install specific skills
npx skills add techstay/some-skills --skill rss-news --skill search-and-extract

# Install for specific agents
npx skills add techstay/some-skills -a opencode -a claude-code

# List available skills without installing
npx skills add techstay/some-skills --list
```

### More Commands

| Command                      | Description                 |
| ---------------------------- | --------------------------- |
| `npx skills list`            | List installed skills       |
| `npx skills find [query]`    | Search for skills           |
| `npx skills remove [skills]` | Remove installed skills     |
| `npx skills check`           | Check for skill updates     |
| `npx skills update`          | Update all installed skills |

> Learn more: [vercel-labs/skills](https://github.com/vercel-labs/skills)

## 📁 Skill Catalog

### Quick Overview

| Skill                                                      | Category          | Summary                                                                                           |
| ---------------------------------------------------------- | ----------------- | ------------------------------------------------------------------------------------------------- |
| [`search-and-extract`](skills/search-and-extract/SKILL.md) | Web & Research    | Multi-backend web search and URL text extraction across 7 providers                               |
| [`rss-news`](skills/rss-news/SKILL.md)                     | Web & Research    | Categorized RSS news aggregator + HN popular blogs full-text fetcher                              |
| [`jellyfin-arsenal`](skills/jellyfin-arsenal/SKILL.md)     | Media & Books     | 6-stage Jellyfin media & ebook pipeline (torrents, qBittorrent, TMDB, subtitles, API, ebooks)     |
| [`kavita`](skills/kavita/SKILL.md)                         | Media & Books     | Read, write, and fetch PDF/EPUB Calibre-style metadata for Kavita                                 |
| [`lyrics-fetcher`](skills/lyrics-fetcher/SKILL.md)         | Media & Books     | Language-aware multi-source lyrics fetcher with LRC & translation support                         |
| [`video-summarizer`](skills/video-summarizer/SKILL.md)     | Video & Subtitles | Bilibili/YouTube transcript, Bilibili hot-comment context, Bailian/online ASR, and local GPU OCR  |
| [`srt-polish`](skills/srt-polish/SKILL.md)                 | Video & Subtitles | Volcano Doubao ASR + AI-driven SRT proofreading with glossary & Premiere bridge mode              |
| [`video-director`](skills/video-director/SKILL.md)         | Video & Subtitles | Plugin-free Premiere Pro rough-cut XML, `.prproj` voice extraction, and highlighted PNG subtitles |
| [`github-starring`](skills/github-starring/SKILL.md)       | Productivity      | GitHub Stars & Star Lists manager with agent-native classification and paced batch apply          |
| [`microsoft-todo`](skills/microsoft-todo/SKILL.md)         | Productivity      | Ergonomic `mstd` CLI for Microsoft To-Do lists, tasks, and checklists                             |
| [`activitywatch`](skills/activitywatch/SKILL.md)           | Productivity      | Local ActivityWatch usage reports, sleep/routine view, and category management                    |
| [`push-and-notify`](skills/push-and-notify/SKILL.md)       | Productivity      | Unified push notification CLI for Telegram, ntfy, and WxPusher                                    |
| [`super-publisher`](skills/super-publisher/SKILL.md)       | Content & Images  | Toutiao articles & WeiTouTiao publisher via Ego Lite / Chrome CDP with anti-AI style guide        |
| [`unsplash-images`](skills/unsplash-images/SKILL.md)       | Content & Images  | High-resolution Unsplash photo search, filtering, and download CLI                                |
| [`mihoyo-status`](skills/mihoyo-status/SKILL.md)           | Gaming            | Real-time stamina/resin, daily check-in, region filtering, and Geetest handling for miHoYo games  |
| [`steam`](skills/steam/SKILL.md)                           | Gaming            | Steam Web API CLI for profiles, libraries, achievements, Workshop, and keyless user reviews       |

### 🔍 search-and-extract

Web search and URL content extraction CLI spanning multiple backends to answer time-sensitive or niche questions. Use for fact verification, getting citations/quotes, finding current information (news, prices, policies, schedules), fetching article text, or whenever uncertainty is high and web verification is needed.

**Features:**

- Seven backends: Tavily, Exa, Ollama Cloud, Jina AI, Parallel Web Systems, Firecrawl, and local SearXNG
- Two commands: `search` (web search) and `extract` (fetch a single URL)
- Auto-selects first available backend; override with `--<service>` flag
- Configurable result limit (`--max-results`, default 10)
- Markdown/plain text output (`\n---\n` separated) on `stdout` optimized for LLM consumption, with diagnostics routed to `stderr`
- API keys configured via environment variables or `scripts/.env`

### 🗞️ rss-news

RSS news aggregation and HN blog fetching skill. `rss-fetch.py` fetches categorized news from configured RSS sources as `[date] title` + summary blocks, while `blog-fetch.py` tracks the 92 blogs from the HN Popularity Contest 2025 with keyword search and full-text Markdown extraction.

**Features:**

- **Categorized news (`rss-fetch.py`)**: 10 categories (China, International, Technology, Finance, Politics, Sports, Science, Health, Entertainment, Culture) with cross-source title deduplication
- **HN popular blogs (`blog-fetch.py`)**: Latest posts from 92 curated tech blogs (`blog-source.json`), keyword search (`-k`), and `--full` Markdown full-text extraction for AI summarization
- Configurable time window (`--within-hours`, default 24h; `0` = no limit)
- Smart 4-hour caching (`--refetch-interval-hours`) with HTTP conditional requests (ETag/Last-Modified) and cross-process file lock protection
- Parallel source fetching with fault tolerance — individual source failures don't halt execution
- `--fetch-only` mode for cache warming without output and `--debug` for diagnostics

### 🧰 jellyfin-arsenal

Six-stage media and ebook pipeline from acquisition to a polished Jellyfin library: search torrents across 9 trackers with magnet resolution (`torrents.py`), drive downloads through qBittorrent WebUI API, rename movies/shows/anime into Jellyfin-compatible layouts (`tmdb.py`), download Chinese subtitles (`subtitle_search.py`), translate subtitles agent-natively (`subtitle_translate.py`), manage and control your Jellyfin server directly via REST API (`jellyfin.py`), and search/download ebooks (`ebooks.py`). One directory, one `.env`, one `output/` folder.

**Features:**

- **Acquisition (`torrents.py`)**: 9 parallel tracker sources (ThePirateBay, 1337x, Nyaa, YTS, EZTV, FitGirl, SubsPlease, BitTorrented, UIndex) plus AnimeGarden/AniBT whole-series packs; ranked table, JSON output, magnet resolution by rank
- **Download client**: qBittorrent (Enhanced Edition recommended) WebUI API control — add magnets, monitor progress, pause/resume
- **Library ingest (`tmdb.py`)**: TMDB metadata lookup, NFO + poster generation, manually-reviewed rename workflow with absolute no-delete safety (`Rubbish/` folder), deepest-path-first ordering, append-only `rename-log.md`, and comprehensive Jellyfin naming rules
- **Subtitle download (`subtitle_search.py`)**: Dual-source assrt.net official API (token, 5 req/min quota) + SubHD reverse-engineered chain (no login) with Ego Lite / Chrome CDP fallback for Cloudflare challenges
- **Subtitle translation (`subtitle_translate.py`)**: Agent-native `export -> translate -> verify -> apply` lifecycle, dynamic glossary for term consistency, 1-to-1 cue parity verification, millisecond-accurate Jellyfin re-assembly — zero external API keys
- **Jellyfin Library & Remote Control (`jellyfin.py`)**: Direct REST API integration to list virtual libraries, trigger library scans, search indexed items, inspect active playback sessions, and remotely control playback or display popup messages
- **Ebooks (`ebooks.py`)**: Search and download ebooks from Z-Library (EAPI) and Anna's Archive (HTML search + member fast-download API) directly into `JELLYFIN_DIR_BOOKS` or `output/ebooks/`
- **Automated post-download ingest**: Guided fansub-first workflow from download completion to renaming, subtitle matching, library transfer, and Jellyfin scan trigger

### 🔔 push-and-notify

Send push notifications to multiple messaging endpoints from a single unified CLI. Supports Telegram, ntfy, and WxPusher (WeChat push) as independent subcommands — credentials are only needed for the services you use.

**Features:**

- Three notification services in one tool:
  - **Telegram** — via Telegram Bot API
  - **ntfy** — via ntfy topics (supports custom servers and auth tokens)
  - **WxPusher** — WeChat push notifications (supports multiple recipients)
- Multi-line content normalization (handles Windows/Mac/Unix line endings and escaped newlines)
- Uniform CLI interface: `uv run notify.py <service> <title> <content>`
- YAML-formatted success/failure status output; errors go to `stderr` via loguru
- Each service's credentials are independently configured via `.env`

### ⏱️ activitywatch

Retrieve and analyze local ActivityWatch time tracking data, plus manage category configuration. Queries a running ActivityWatch server and returns formatted application usage duration and percentages for daily, weekly, or monthly periods. Automatically filters out AFK periods and uses local timezone.

**Features:**

- `activity` command (`a` alias) — daily, weekly, or monthly reports with category breakdown
- Pin reports to a specific date (`YYYY-MM-DD`), week, or month (`YYYY-MM`)
- `--routine` view — per-day first/last activity timestamps and active duration to inspect sleep and daily schedules
- Configurable top-N results (`--top`, default 10) and per-app focus session timelines
- Custom server URL support (`--url`, default `http://localhost:5600`)
- `category` command (`c` alias) — get/set ActivityWatch category rules with automatic backup, plus `category unclassified` to find unmatched apps/titles

### 🎵 lyrics-fetcher

Fetch song lyrics from multiple sources — Genius, LRCLIB, NetEase Cloud Music, and QQ Music — with automatic language-aware fallback. Search a single song, an artist's catalog, or a full album, and print lyrics as clean title + lyrics blocks.

**Features:**

- Four sources: Genius (English, annotations), LRCLIB (J-pop, anime, VOCALOID), NetEase (Chinese, J-pop, ACG), QQ Music (Chinese, supplementary) — only Genius needs an API key
- `--source auto` (default) walks a language-aware fallback chain: Latin titles go `genius → lrclib → netease → qq`; CJK titles go `qq → netease → lrclib → genius`
- Three subcommands: `song` (single track), `artist` (full catalog), and `album` (full album)
- Preserves plain lyrics alongside time-synced LRC, translations, and romaji when available
- Optional artist hint (`-a/--artist`) as a soft tiebreaker for same-title songs; strips `[Chorus]`/`[Verse]` headers by default (`--keep-headers` to retain)
- Term exclusion (`--excluded-terms`), `txt`/`json` output, `--save` to `output/`, and `--max-songs` cap for artists

### 📰 super-publisher

Publish articles and social media micro-posts on Toutiao (今日头条 / 头条号) via Ego Lite (preferred) or Chrome/Edge CDP. Supports one-step direct publishing, manual review mode (default), Markdown article importing with inline image rendering, and multi-image WeiTouTiao (微头条) posts.

**Features:**

- **WeiTouTiao (微头条)**: Social micro-posts with topic tags (`#topic#`), paragraph preservation, and up to 9 attached images
- **Articles (图文/文章)**: Long-form Markdown rendering with inline local image uploads, cover image support, or `--no-cover` mode
- **Editorial style guide (`references/weitoutiao-style.md`)**: Built-in anti-AI writing rules, before/after examples, and a pre-publish checklist for natural WeiTouTiao copy
- **Default manual review mode**: All publishing operations default to `--mode manual` (fills content into the editor for human review) — never auto-submits unless explicitly requested
- **One-step direct execution & isolated tabs**: Handles browser connection, new tab creation, page loading, and login checks internally without touching existing user tabs
- **AI declaration**: WeiTouTiao posts auto-check the "AI-generated content" declaration by default; disable with `--no-ai-declaration`
- **Browser connection**: Prefers Ego Lite (`ego-browser nodejs`) and falls back to Chrome/Edge CDP with automatic `DevToolsActivePort` discovery (supports Chrome 136+ dynamic WebSocket endpoints)

### ⭐ github-starring

Manage GitHub Stars and Star Lists via `GITHUB_TOKEN` (PAT) or `gh` CLI, with an agent-native classification workflow so the AI agent can autonomously decide which Star List(s) each starred repository belongs to.

**Features:**

- `stars.py` — star/unstar repos (with optional `--list` immediate assignment), list with language (`-l`), keyword (`-q`), topic (`-t`), list (`--in-list`), and unclassified (`-u`) filters, inspect repo details & list memberships (`info`), check starred status, and sync all stars to `output/stars.toml`
- `star_lists.py` — create, edit (`edit` name/description/privacy), delete, list (`--no-sync` cache support), and inspect (`show`) Star Lists; safely add, remove, or move (`move-repo`) repos across lists while preserving existing multi-list memberships
- `recommend.py` — `context` exports Star List profiles plus each target repo's description, topics, and language (optionally a README excerpt via `--readme`) so the AI Agent reads and classifies them itself; `apply` batches mutations per repo with merge-by-default (`--replace` and `--dry-run` supported), running them on a paced thread pool that stays inside GitHub's rate limits (`--workers`, `--rate`)
- `main.py` — unified router with a single `sync` command that refreshes both TOML files
- REST `/user/starred` for star operations; GraphQL `createUserList` / `updateUserList` / `deleteUserList` / `updateUserListsForItem` for list operations
- Automatic retry on transient GitHub errors (502/503/504/429/EOF) and cached `node_id` resolution
- TOML output with full repo metadata (`full_name`, `language`, `topics`, `starred_at`, `node_id`, etc.)

### 🎬 video-summarizer

Turn a Bilibili or YouTube video URL into a transcript with one command. Probes for uploader-uploaded subtitles first; when none exist, downloads audio and transcribes it via a pluggable ASR fallback chain, or reads burned-in subtitles directly via local GPU OCR, and can pull full Bilibili video context including hot comments.

**Features:**

- **Five commands**: default/`run` (subtitles, else audio + transcribe), `subs` (subtitles only), `download` (audio only), `transcribe` (local audio file), and **`info`** (Bilibili UP profile, stats, tags, full description, and top hot comments with most-liked replies via WBI-signed API, saved as `output/<title>.info.txt`)
- **Subtitle-first**: YouTube uploaded tracks are preferred (automatic captions ignored); Bilibili "AI 字幕" filtered out by key; `yt-dlp` driven in-process as a library
- **Pluggable ASR chain**: Alibaba Cloud Bailian (阿里云百炼) free-quota model pool first, then online providers in `scripts/.env` key order, then local FunASR server, then a per-backend error report
- **Local Video OCR (`--video` / `--both`)**: Downloads the lowest video stream (`≤480p`) and extracts hard-coded subtitles locally with VideoSubFinder + PP-OCRv5 on GPU (auto-bootstrapped in an isolated `tools/vse/.venv` environment); `--both` outputs ASR and OCR transcripts together for cross-checking
- **Automatic cookies**: Exported on demand from Ego Lite (preferred) or Chrome via CDP into `cookies/<domain>.txt` with automatic refresh on stale/risk-control responses
- Transcripts saved cleanly to `output/<video title>.txt` (and `.ocr.txt` / `.info.txt`) at the skill root

### 📝 srt-polish

Generate initial SRT subtitles via Volcano Engine Doubao ASR and polish/correct ASR-generated SRT files with an AI-driven workflow. The helper script strips timestamps so the AI edits clean numbered text against a growing domain glossary, then validates and stitches everything back into `.polished.srt`.

**Features:**

- **Volcano Engine Doubao ASR (`volc_asr.py`)**: Generate initial SRTs straight from audio/video using Volcano's 20-hour free quota, with word-level re-segmentation (`--max-chars`, `--max-duration-ms`, pause-aware splitting, optional `--speakers`) so long utterances become readable cues
- `extract` command strips timestamps and sequence numbers for token-efficient AI plain text editing
- `apply` command stitches polished text back into valid `.polished.srt` with strict block validation (missing / duplicate / reordered blocks caught before output) and optional `--drop-empty` to remove hallucinated cues
- Chunked processing of long subtitles via `--start` / `--end` range extraction; multi-file `apply` supported
- Preserves formatting tags (`<i>`, `<b>`, `{\an8}`) and multi-line/bilingual structures; keeps domain proper-noun glossaries under `glossary/` and artifacts in gitignored `output/`
- Runs headless under the **Premiere Voice Subtitle** bridge: `TASK.md` drives the workflow inside a per-sequence job folder (`voice.mp3`, `asr.srt`, `subtitles/<sequence>.v<N>.srt`, `report.md`) and the panel imports the result

### 🎮 mihoyo-status

Fetch real-time stamina, energy, daily commissions/tasks, expedition progress, and recovery countdowns for miHoYo/HoYoverse games (Genshin Impact, Honkai: Star Rail, Zenless Zone Zero, Honkai Impact 3rd). Also performs automatic daily check-in (event/luna sign) for the four CN games.

**Features:**

- **Game status**: Concurrent multi-game queries for all bound roles — Original Resin (Genshin), Trailblaze Power (Star Rail), Battery Charge (ZZZ), Stamina (Honkai 3rd), plus recovery timers, expeditions, daily commissions, and `--json` output
- **Automatic daily check-in**: Luna sign-in for all four CN games with per-game deduplication (once per day) and random pacing between games
- **Region filtering (`--region cn|global|all|auto`)**: Automatically queries only configured regions so CN-only setups skip Global endpoints cleanly without `-100` warnings
- **Automatic credential discovery**: Reads live sessions directly from Starward launcher databases (including 0.19+ `AndroidDeviceInfo` profiles), Chromium/WebView2 browsers, environment variables, or saved configs
- **Dynamic Secret (DS2) signing**: Official DS algorithms for takumi-record and HoYoLAB endpoints with device fingerprint binding and rotation
- **Browser login (Ego Lite / CDP)**: Prefers Ego Lite or attaches to Chrome/Edge via CDP (`DevToolsActivePort` auto-discovery for Chrome 136+) to capture a complete risk-control-friendly BBS session
- **Risk-control handling**: Automatic Geetest (slider captcha) flow for `retcode 1034` / `10041` risk control — opens a local Geetest page, captures the solution, and retries the request

### 📚 kavita

Read, write, and fetch ebook metadata (title, author, series, volume/index) for PDF and EPUB files so Kavita's scanner groups them correctly. Writes Calibre-style `calibre:series` / `calibre:series_index` fields that Kavita reads natively, with no Calibre installation required.

**Features:**

- `read` — inspect PDF/EPUB metadata as a human-readable table or JSON
- `write` — manually update title, authors, series, series-index, summary, tags, publisher, publish-date, language, or ISBN directly in the file
- `fetch` — look up metadata from Hardcover (default, GraphQL), Open Library (no key), Google Books (best for Chinese books), or 中国国家图书馆 OPAC (NLC, no key); `--source auto` chains Hardcover → Open Library → Google Books
- `apply` — apply JSON metadata to a PDF/EPUB file (accepts stdin pipe, `--meta` string, or `--meta-file`)
- Uses `pikepdf` for PDF and EPUB OPF for EPUB — no Calibre dependency
- Only Hardcover and Google Books need API keys; `read`, `write`, Open Library, and NLC work key-free

### 🖼️ unsplash-images

Search and download free high-resolution images from Unsplash via the official Unsplash API. Supports keyword search, orientation/color filtering, interactive preview, and confirmed download to a local output directory.

**Features:**

- `search <query>` — keyword search with `-o/--orientation` (landscape, portrait, squarish), `-c/--color` filter, `-p/--per-page` (1–30), and interactive mode (default) to select images by index
- `download <photo_id>` — download a specific photo directly by its Unsplash ID
- `random [query]` — get random photos optionally filtered by search term, with `-c/--count` (1–30)
- Download size options: `thumb`, `small`, `regular` (default), `full`, `raw`
- Non-TTY fallback: interactive prompts are auto-skipped when running from an AI agent or script — results are listed without downloading
- Rate limit awareness: demo API keys allow 50 requests/hour; the tool exits with a clear quota message instead of a raw HTTP error
- Requires an Unsplash `UNSPLASH_ACCESS_KEY` via `scripts/.env` (never committed)

### 📝 microsoft-todo

Command-line interface and AI agent skill for managing Microsoft To-Do task lists, tasks, and checklist items via the Microsoft Graph API. Inspired by Todoist CLI (`td`) ergonomics and workflows.

**Features:**

- **Ergonomic CLI (`mstd`)**: Daily views (`today`, `inbox`, `lists`, `completed`) and full lifecycle commands (`task`, `list`, `step`)
- **Flexible List Resolution**: Targets lists by user-friendly names (e.g. `--list "Work"`) or Graph IDs
- **Subtask & Checklist Support**: Manage nested steps with full CRUD capabilities
- **Zero-Friction Auth**: Simple browser-based Device Code Flow via MSAL (`mstd auth login`) with automatic token refresh and local caching
- **Agent-Ready**: Machine-readable `--json` output across all commands for LLM consumption

### 🎮 steam

Command-line wrapper around the public Steam Web API plus a keyless user-reviews lookup chain. Query profiles, owned/recent games, achievements, game stats, news, current player counts, Workshop items, Store follows, and user review scores from the terminal with richly formatted output.

**Features:**

- **Profile & social**: `profile`, `friends`, `bans`, `groups`, `level`, `badges`, `badge-progress`, vanity URL `resolve`
- **Library & playtime**: Owned games (`games`) and recently played games (`recent`) with playtime formatting
- **Achievements & stats**: Player `achievements`, numeric `stats`, game `schema`, and global unlock percentages
- **User reviews (`reviews <appid>`, no API key)**: 3-source fallback chain (`store.steampowered.com/appreviews` JSON → store page scrape via `selectolax` → SteamSpy API) returning rating, positive %, total/recent counts, Metacritic, price, and release date; supports `--language`, `--reviews N`, `--source`, and `--json`
- **Public game info (no API key)**: Current `players`, app `news`, `global-achievements`, `up-to-date` version checks, game `servers`
- **Workshop & Store**: `workshop` file details, `collection` contents, `followed`, and `followed-count`
- API key / default SteamID resolved from CLI flag, environment variable, skill-root `.env`, or local `config` (stored in `~/.config/steam`)

### 🎬 video-director

Plugin-free agentic Premiere Pro workflow for game story commentary videos: rough-cut raw gameplay recordings with 4-color timeline markers, extract timeline-aligned narration audio directly from saved `.prproj` files without a UXP plugin, and differentially render preset-styled highlighted subtitles with in-place Premiere Pro hot-reload.

**Features:**

- **Game story rough-cut (`story-analyze` / `story-export`)**: Combines ASR dialogue transcripts, silence detection, and fast FFmpeg scene-cut detection to export non-destructive Premiere Pro FCP7 XML sequences with pre-cut clips and 4-color duration markers (`green` story, `yellow` highlight, `blue` transition, `red` filler; optional `--filler-v2` disabled track)
- **Plugin-free `.prproj` voice extraction (`pr-inspect` / `pr-voice`)**: Strictly read-only gzip-XML parser for Premiere Pro projects that auto-detects narration tracks and assembles timeline-exact voice audio via FFmpeg (`atrim`, `atempo`, `adelay`, `amix`, optional ASR loudness cleanup)
- **Unified ASR fallback (`transcribe`)**: Volcano Doubao (`volc_asr.py`) → Alibaba Cloud Bailian (`paraformer-v2`) → local Whisper CLI
- **Preset highlighted subtitles (`sub-prepare` / `sub-render`)**: Supports inline `==emphasis==` and `!!hype!!` markup across 4 built-in game presets (`game-story`, `game-hype`, `game-roast`, `game-minimal`)
- **Differential transparent PNG renderer**: Uses Playwright + local Edge/Chrome (zero extra browser downloads) with per-cue hash caching, in-place PNG overwrite for Premiere hot-reload, optional native Premiere Basic Motion scale pop-in keyframes, clean `.polished.srt` backup, and an offline `review_gallery.html`

## ⭐ Star History

<a href="https://www.star-history.com/?repos=techstay%2Fsome-skills&type=date&legend=top-left">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/image?repos=techstay/some-skills&type=date&theme=dark&legend=top-left" />
    <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/image?repos=techstay/some-skills&type=date&legend=top-left" />
    <img alt="Star History Chart" src="https://api.star-history.com/image?repos=techstay/some-skills&type=date&legend=top-left" />
  </picture>
</a>
