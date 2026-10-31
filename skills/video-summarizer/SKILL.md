---
name: video-summarizer
description: >
  Turn a Bilibili or YouTube video URL into a transcript with one command: the
  default command probes for uploader-uploaded subtitles first (YouTube
  automatic captions are ignored; Bilibili "AI 字幕" are filtered out by key),
  and only when no manual track exists downloads the audio as mp3 and
  transcribes it via an ASR fallback chain — a Bailian (阿里云百炼) free-quota
  model pool first, then online providers in the order their API keys appear in
  scripts/.env, then a user-managed local FunASR server, then a per-backend
  error report and a non-zero exit. `--video` replaces the audio route with a
  local OCR of the video's burned-in subtitles (lowest video stream, ≤480p,
  VideoSubFinder + PP-OCRv5 on the GPU); `--both` runs ASR first and then OCR
  and prints both transcripts for cross-checking. yt-dlp is driven in-process as a library
  (no external binary). Cookie handling is fully automatic — site cookies are
  exported from Ego Lite (preferred, via the ego-browser CLI) or the always-on
  Chrome instance over the DevTools Protocol (CDP) into cookies/<domain>.txt,
  refreshed when missing or stale, and the download is retried once after a
  forced refresh on an auth/anti-bot error; if neither browser is available the
  command exits with an error report. Five commands: default/run (subtitles,
  else audio + transcribe), subs (subtitles only), download (audio only),
  transcribe (local audio file), info (Bilibili video context — UP info,
  description, stats, tags, and the top hot comments, each with its most-liked
  replies (like order, capped) — no transcript, no ASR). Use when the user asks
  to summarize a video,
  transcribe video audio, get key points from a video link, or extract text from
  a video; for Bilibili videos also run `info` alongside the transcript to give
  the summary its full context.
license: MIT
version: "6.0.0"
---

# Video Summarizer

Turn a Bilibili or YouTube URL into a transcript with **one command**:

```bash
cd skills/video-summarizer
# Standard module runner (Python >=3.12)
python -m scripts.main "<URL>"
# Or via uv
uv run video-summarizer "<URL>"
```

`run` is the default command, so the bare URL goes straight through the whole
pipeline:

```
URL ──▶ probe uploader subtitles ──▶ found ──▶ transcript ──▶ stdout
     │
     └─ none ─▶ (default) mp3 + ASR chain ────────▶ transcript ──▶ stdout
              │ ( --video) ≤480p video + local OCR ─▶ transcript ──▶ stdout
              │ ( --both ) ASR transcript, then the OCR transcript below it
```

1. **Probe for uploader-uploaded subtitles.** Only real uploads count:
   YouTube's `automatic_captions` are ignored and Bilibili's "AI 字幕"
   (`ai-zh`, …) are filtered out — machine-made captions lose to our own ASR.
   A manual track costs one small HTTP request and keeps the uploader's own
   spelling and punctuation, so it always wins — in every mode, `--video` and
   `--both` included.
2. **Otherwise download the audio as mp3** (mono 48 kbps, kept in the
   working dir `scripts/downloads/` so a failed ASR run can be retried with
   `transcribe` without re-downloading — auto-created on demand, safe to
   delete, never cleaned automatically).
3. **Transcribe via the ASR fallback chain**, printing the transcript to
   stdout. The AI agent then reads it and summarizes per the user's request.

With `--video` steps 2–3 become: download the lowest video-only stream (≤480p)
to `scripts/downloads/video/<id>.mp4` and read its burned-in subtitles with the
local OCR engine (see **Video OCR** below). With `--both` the ASR route runs
first and the OCR route second; both transcripts are printed, ASR above OCR.

Every transcript is saved to the skill-level **`output/` directory** (i.e.
`skills/video-summarizer/output/`, next to `SKILL.md`) — this is the single
canonical transcript location; never write transcripts under `scripts/`.

Cookies are fully automatic: yt-dlp always receives the site's cached cookie
file, re-exported from **Ego Lite** (preferred when installed and running) or
the running Chrome over CDP whenever it is missing or stale. If neither browser
is running when a cookie refresh is needed, the command exits with code 2 and
reports the error. No manual browser work.

## Commands

| Command                                     | Action                                                        |
| ------------------------------------------- | ------------------------------------------------------------- |
| `uv run video-summarizer "<URL>"`           | **Default** — subtitles if the video has them, else mp3 + ASR  |
| `uv run video-summarizer run "<URL>"`       | Identical explicit form of the default                        |
| `uv run video-summarizer "<URL>" --video`   | Subtitles if present, else ≤480p video + local OCR of the hard-coded subtitles |
| `uv run video-summarizer "<URL>" --both`    | Subtitles if present, else ASR **and** OCR; both transcripts printed (ASR first) |
| `uv run video-summarizer subs "<URL>"`      | Uploader subtitles only — exits non-zero when there are none  |
| `uv run video-summarizer download "<URL>"`  | Audio as mp3 only; the file path is printed to stdout         |
| `uv run video-summarizer transcribe <file>` | Transcribe a local audio file via the ASR chain               |
| `uv run video-summarizer info "<URL>"`      | Bilibili context only: UP info, description, hot comments + replies |

`--video` and `--both` exclude each other (exit code 2 when both are given).

Every command that produces a transcript (`run`, `subs`, `transcribe`) also
**saves it to the skill-level `output/<video title>.txt`** — the `output/`
directory at the skill root (`skills/video-summarizer/output/`, UTF-8,
Windows-forbidden characters replaced with `_`, timestamp fallback name when
the title is empty). This is the only transcript save location. The saved file
carries the same `[marker]` + `---` header as stdout; stdout is unchanged and
still prints the full transcript. The one exception: with `--both` the ASR
transcript keeps `output/<title>.txt` and the OCR transcript is saved next to
it as `output/<title>.ocr.txt`; with `--video` the OCR transcript is the one
saved as `output/<title>.txt`.

`info` takes two extra arguments: `--comments N` (default 15) sets how many
top hot comments are included — `--comments 0` skips the comment section
entirely; `--replies N` (default 20) caps each comment's replies at the
`N` most-liked ones (the reply endpoint answers in time order and ignores
its `sort` flag, so up to 100 replies are scanned and like-sorted
locally), with a
"…（共X条回复，仅显示点赞前N条）" hint line when the thread is truncated
— `--replies 0` skips replies. Otherwise the same rule holds: no other
flags, everything else is configuration, not CLI surface.

## Bilibili video context (`info` command)

`info "<URL>"` adds the context *around* a Bilibili video via the official web
API (read-only; no likes, coins, or posts are ever sent):

* **UP info** — name, UID, fans, level, video count, total likes received,
  verification, signature
* **Video info** — title, BV号, publish time, duration, play/danmaku/like/
  coin/favorite/share/reply counts, tags, and the full 简介 (description)
* **Hot comments** — the top `--comments` (10–20 is the sweet spot) comments
  in hot mode, each followed by **its most-liked replies** (like order,
  capped at `--replies`, default 20 per comment)

The block prints to stdout with the `[Video context: bilibili]` marker and is
saved as `output/<title>.info.txt` next to the transcript. The reply endpoints
are WBI-signed and the calls reuse the same automatic browser-cookie export as
the download path; a risk-control answer (-352) triggers one cookie refresh +
retry, then a clear error with exit code 1.

**When summarizing a Bilibili video, run `info` alongside `run`/`subs`** — the
transcript alone misses what the community thinks, how popular the video is,
and what the uploader says in text form. Accepts a bilibili.com video URL, a
`b23.tv` short link (resolved via redirect), or a bare `BV…`/`av…` id.
`info` is Bilibili-only: on a YouTube URL it exits 1 with a clear error.

## Video OCR (`--video` / `--both`)

ASR mishears names, numbers and jargon; a video with hard-coded subtitles
carries the uploader's own text on screen. `--video` reads that text instead
of transcribing — fully local, no API, no quota:

1. **Download the lowest suitable video-only stream** (`bv*`, no audio): the
   best stream ≤480p, else ≤720p, else whatever exists, H.264 preferred. The
   file is `scripts/downloads/video/<video id>.mp4` (ASCII id, never the
   title — the engine refuses non-ASCII/space paths) and is kept for retries;
   yt-dlp skips it when it already exists. A 35-minute video is ~90 MB.
2. **Find the subtitle frames** with VideoSubFinder inside the search area
   `OCR_SUBTITLE_AREA` (default the bottom 21% of the frame, full width — the
   VSE GUI's default). It only looks there, so watermarks, logos and on-screen
   text elsewhere are never read.
3. **Read them** with PP-OCRv5 (`auto` mode: `server` det+rec models on GPU,
   `mobile` on CPU; CUDA is used when the Paddle build supports it), then
   Levenshtein-dedup the lines and write `<id>.srt` next to the video.
4. The srt is rendered into the same flowing transcript text as every other
   source and printed with the marker `[OCR engine: video-subtitle-extractor]
   (<lang>, <mode>, <n> cues)`.

**Engine:** `tools/vse/` is a checkout of
[YaoFANGUK/video-subtitle-extractor](https://github.com/YaoFANGUK/video-subtitle-extractor)
(v2.2.0, Apache-2.0) with its own Python 3.12 venv (`tools/vse/.venv`) — its
pinned Paddle/Qt stack never mixes with this project's dependencies. On first
use the venv is built automatically with `uv` (clone → venv → requirements →
`paddlepaddle-gpu` cu126, whose wheel bundles the NVIDIA runtime libs, so no
local CUDA toolkit is needed; ~3 GB, a few minutes). `OCR_AUTO_INSTALL=0`
turns that off and makes a missing venv an error. Set `OCR_PADDLE_PACKAGE` to
an empty string for the CPU build. The engine is started through
`scripts/vse_run.py`, a thin wrapper that works around an upstream bug in its
command-line entry (`manage_process` is called with an argument it does not
take, which crashed the run and orphaned the OCR worker).

**When to use which**

- Default (ASR): the normal route. Fastest for long videos and works on any
  video, including ones without on-screen subtitles.
- `--video`: the video visibly has burned-in subtitles and exact wording
  matters (names, quotes, numbers). Expect the uploader's own punctuation and
  wording. OCR errors are visual (已/己, 未/末) rather than homophone-based.
- `--both`: a cross-check. Read both transcripts; where they agree the text is
  as good as certain, where they differ one of them is wrong (ASR: homophone;
  OCR: look-alike glyph). Either route failing does not hide the other, but
  the exit code is non-zero (1) so a half-checked video is never mistaken for
  a complete one.

**Settings (env, `scripts/.env`)**

```
OCR_MAX_HEIGHT=480            # best video-only stream up to this height
OCR_FALLBACK_MAX_HEIGHT=720   # next tier when nothing <= OCR_MAX_HEIGHT exists
OCR_LANGUAGE=ch               # engine language keys: ch, chinese_cht, en, japan, korean, …
OCR_MODE=auto                 # auto | fast (mobile models); accurate is rejected (see below)
OCR_SUBTITLE_AREA=0.78,0.99,0.05,0.95   # ymin,ymax,xmin,xmax as fractions of the frame
OCR_KEEP_VIDEO=1              # 0 = delete the video once the srt exists
OCR_TIMEOUT_SEC=7200
OCR_AUTO_INSTALL=1            # 0 = never build the engine venv
OCR_PADDLE_PACKAGE=paddlepaddle-gpu==3.3.1   # empty = CPU build
OCR_PADDLE_INDEX=https://www.paddlepaddle.org.cn/packages/stable/cu126/paddlepaddle-gpu/
```

Measured here (RTX 4070 Ti SUPER, `auto` mode): a 35-minute 852×480 video —
19 s download, ~170 s OCR end to end, 898 cues. `--both` on the same video:
ASR (SiliconFlow SenseVoiceSmall) + OCR in 321 s total. Against each other,
the OCR text used the uploader's wording where ASR guessed homophones
(OCR 儒法两家 / 严刑峻法 / 不归杨则归墨 vs ASR 比如法两家 / 言行峻法 /
不归羊则归莫), but the OCR transcript was ~17% shorter: VideoSubFinder
hands over fewer frames while big animated captions or full-screen classical
text are on screen, so some subtitle lines are never read (the OCR model
itself reads them fine when given the frame). Animated captions *inside* the
search area are read as subtitles. Hence `--both` for anything where
completeness matters: ASR has the gaps covered, OCR has the spellings.
The engine's full console output of the last run is
`scripts/video-ocr-engine.log`.

`OCR_MODE=accurate` (VSE's per-frame detector, meant to close exactly those
gaps) is **not supported here and is rejected with an error**: it runs a
detection *and* a full OCR on every frame in the main process (its own ETA
was ~1 s/frame → ~15 h for the video above) and, driven headless through the
wrapper, it deadlocked after a few frames on both the full video and a 20 s
clip (reproduced; CPU idle, no progress).

### When the default command fails

Read the error on stderr, then retry the failing stage individually:

- Download/auth trouble → `download "<URL>"`, inspect the printed mp3 path.
- ASR trouble → the mp3 from the failed run is still in `scripts/downloads/`,
  so `transcribe <that-file>` retries transcription without re-downloading.
- Not sure the video even has subtitles → `subs "<URL>"` probes and prints
  them, or exits non-zero with a clear message.

## ASR chain and error reporting

```
Bailian free-quota pool (BAILIAN_ASR_MODELS order) → online providers
(in scripts/.env API-key line order) → local FunASR server → stop
```

### Tier 0 — Bailian free-quota pool

Bailian hands every account a set of ASR models with their own free quota
(`bl usage free --all --sort remaining` lists them with remaining volume and
expiry). The skill walks `BAILIAN_ASR_MODELS` in order and takes the first
model that returns text. Defaults, both verified working here:

| #   | Model                                | Free quota (measured) | Expires    | Shape                    |
| --- | ------------------------------------ | --------------------- | ---------- | ------------------------ |
| 1   | `qwen-audio-3.1-asr-flash`           | 983,387 / 1,000,000   | 2026-12-21 | sync, fast, ≤300 s audio |
| 2   | `qwen-audio-3.1-asr-flash-filetrans` | 1,000,000 / 1,000,000 | 2026-12-21 | async, long audio (1 h+) |

Calls go straight to the DashScope HTTP API — no CLI login state involved:

1. `GET /api/v1/uploads?action=getPolicy&model=…` returns an OSS upload policy;
   a multipart POST to `upload_host` then yields an `oss://…` object URL.
2. Sync models → `POST /api/v1/services/aigc/multimodal-generation/generation`
   (`X-DashScope-SSE: disable`, `input_audio` content).
3. Async models (`-filetrans`) → `POST /api/v1/services/audio/asr/transcription`
   with `X-DashScope-Async: enable`, then poll `GET /api/v1/tasks/{task_id}` and
   download `results[].transcription_url`.

Every request that carries an `oss://` URL also sends
`X-DashScope-OssResourceResolve: enable`; without it the service answers
`REQUEST_INVALID_FILE_URL_VALUE` / `FILE_DOWNLOAD_FAILED`.

**API-key priority:** `DASHSCOPE_API_KEY` → `BAILIAN_ASR_API_KEY` → the OpenCode
config (`provider.<name>.options.apiKey` under `~/.config/opencode/`,
`%APPDATA%\opencode\`, …; read-only, `{env:VAR}` references resolved). The key
is never printed, logged, copied, or written to the state file. Override the
endpoint with `BAILIAN_ASR_BASE_URL` (default: the OpenCode provider's baseURL,
else `https://dashscope.aliyuncs.com`).

`bl` stays as an optional second transport: set `BAILIAN_ASR_USE_CLI=1` to force
it (it uses its own login state, `bl auth login`), and it is also used
automatically when direct HTTP is active but no key can be found anywhere. Both
transports normalise the two model families the same way.

**Failure classification is response-driven, never guessed.** Each failure is
classified from the API's own error text/code:

| Signal seen in the response                                        | Action                                 |
| ------------------------------------------------------------------ | -------------------------------------- |
| duration / file-size / format rejected (`AUDIO_DURATION_TOO_LONG`) | skip this model for **this file only** |
| quota / free-tier exhausted (`AllocationQuota`, `free tier`)       | bench 7 days                           |
| auth denied (`InvalidApiKey`, 401/403)                             | bench 7 days                           |
| model missing (`Model not exist`, 404)                             | bench 7 days                           |
| rate limited (`Throttling.RateQuota`, 429)                         | bench 30 min                           |
| network (`ECONNRESET`, timeout)                                    | bench 6 h                              |
| unparseable crash                                                  | bench 24 h                             |

Benched models are stored in `scripts/.bailian_asr_state.json` (model, reason,
deadline — no secrets) and skipped on later runs; a model that succeeds clears
its own memo. Delete that file to retry everything immediately. When the whole
pool is unusable the chain moves to tier 1 — the command, its output format,
and the transcript location do not change.

### Tiers 1–2 — online providers, then local FunASR

- A provider is active only when its API-key line in `scripts/.env` is present
  and non-empty; active providers are tried **in the order the key lines appear
  in the file** (top = highest priority). Reorder the lines to reprioritize.
  SiliconFlow is the reliable backstop.
- When a provider fails, the next one is tried automatically; each failure is
  logged with its exact error.
- If every online provider fails, the pipeline tries the local FunASR server
  (`LOCAL_ASR_BASE_URL`, default `http://127.0.0.1:8000/v1`; user-managed, not
  bundled).
- If that fails too, the command **stops** and prints a per-tier, per-backend
  error report to stderr with a non-zero exit code, so the exact broken backend
  is visible.

The audio is never split: one file, one request, no chunking anywhere in the
pipeline. Providers are classes in `scripts/providers.py` (base URL, endpoint
style, model, and the per-request size limits past which a provider refuses the
file). Two request styles exist: OpenAI-compatible multipart
(`/v1/audio/transcriptions`) and StepFun SSE (`/v1/audio/asr/sse`). To add a
provider, append an `AsrProvider(...)` there and a key line in `.env`. To add a
Bailian model, add its id to `BAILIAN_ASR_MODELS` — no code change.

## Prerequisites

- `uv` (the project manages its own venv; `yt-dlp` is a library dependency —
  no standalone binary needed) and `ffmpeg` on `PATH` (mp3 extraction, duration
  probing, and container conversion for providers with a format whitelist).
- **Ego Lite** (preferred, driven through `ego-browser nodejs`) **or** Chrome/Edge
  running with remote debugging enabled (CDP fallback). When Ego Lite is not
  running, the CDP endpoint is discovered automatically from the
  `DevToolsActivePort` file in Chrome's user-data directory (line 1 = dynamic
  port, line 2 = the secret browser WebSocket path used by Chrome 136+, where
  HTTP `/json` discovery is disabled). Override the profile location with
  `CHROME_USER_DATA_DIR`, or force an endpoint with `CHROME_CDP_HOST` /
  `CHROME_CDP_PORT` in `scripts/.env` (unset port = discover; legacy fallback
  port 9222). If neither Ego Lite nor a CDP browser is available when cookies
  must be exported, the script exits with code 2 and reports the error.
- **Chrome 136+ permission prompt:** the first connection to the dynamically
  discovered endpoint may make Chrome show a remote-debugging confirmation
  dialog; click "Allow" (the handshake can take several tens of seconds,
  budget configurable via `CDP_CONNECT_TIMEOUT_SEC`, default 60s). The
  approval persists for the browser session.
- At least one ASR backend: an API key in `scripts/.env` (copy
  `.env.example`) and/or a running local FunASR server.
- For `--video` / `--both` only: `git` and `uv` to build the OCR engine venv on
  first use (automatic), and an NVIDIA GPU for the CUDA path (CPU works too,
  just slower — set `OCR_PADDLE_PACKAGE=` empty for the CPU build).
- A DashScope API key for tier 0: the skill reads `DASHSCOPE_API_KEY` (or
  `BAILIAN_ASR_API_KEY`) first, then the OpenCode config, so an OpenCode setup
  that already talks to Aliyun needs nothing copied. Free-quota models cost
  nothing until the quota runs out. No key at all is not fatal: the tier is
  skipped (or the `bl` CLI is tried if it is installed) and the online providers
  take over. Install + `bl auth login` only if you want the CLI transport.

## Hard rules

| Rule                                                                          | Why                                                                                                                                                                                                                                                                                                                                     |
| ----------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Uploader subtitles before ASR                                                 | A manual track is one cheap request with the uploader's own names and punctuation; ASR costs a download, a metered request, and proper-noun errors. Never reach for ASR on a video with a usable manual track.                                                                                                                          |
| Never split audio                                                             | One file, one request — no chunking code exists anywhere in the pipeline. Exceeding a provider's size/duration limit is reported with the exact numbers, and every provider error is surfaced verbatim. **Stop and report** — never trim, split, or re-encode the audio as a workaround.                                                |
| Keys are user-managed                                                         | Never invent, patch, or probe for a key. Bailian is the one place quota is decided at runtime, and only from the API's own error for a model the pool actually called (never by polling a quota API). On `HTTP 402` / `HTTP 401` / `risk blocked` from the other providers: report the exact error and wait for the user's instruction. |
| Cookies are automatic                                                         | Never hand-manage cookie files; the script exports/refreshes them over CDP and never touches existing browser tabs.                                                                                                                                                                                                                     |
| OCR is opt-in and never replaces ASR silently | The default command always transcribes; `--video`/`--both` are explicit requests. An OCR failure is reported with the engine's own output and a non-zero exit — never swapped for an ASR transcript the caller did not ask for. |
| Transcript → stdout **and** skill-level `output/<title>.txt`, errors → stderr | Transcripts always go to the skill-root `output/` dir (see `TRANSCRIPT_OUTPUT_DIR`); never discard stderr when redirecting output, because an empty transcript plus a swallowed error looks like success.                                                                                                                               |

## Output format

A single-line source marker first, then `---`, then the transcript:

```
[Subtitles: manual/zh-CN]
---
各位观众朋友们大家好……
```

```
[ASR engine: auto]
---
今天我们来聊聊西贝和罗永浩……
```

Which ASR provider actually produced the text is logged to stderr.

```
[OCR engine: video-subtitle-extractor] (ch, auto, 898 cues)
---
人生在世我们应该都想过同样的问题……
```

`--video` prints just the OCR block. `--both` prints the ASR block, a blank
line, then the OCR block:

```
[ASR engine: auto]
---
……transcript from the audio……

[OCR engine: video-subtitle-extractor] (ch, auto, 898 cues)
---
……text read from the on-screen subtitles……
```

## Troubleshooting

- **Everything fails, no usable ASR backend** — the final error lists each
  tier and backend with its failure. Fix: set `DASHSCOPE_API_KEY` (or check the
  OpenCode config / run `bl auth status` when using the CLI transport), add a
  free-quota model to `BAILIAN_ASR_MODELS`, add/replace a key in
  `scripts/.env` (order = priority), or start the FunASR server, then retry. A
  non-zero exit means no transcript was produced — never summarize an empty
  result.
- **`Bailian ASR model '…' benched`** — that model answered with a quota /
  auth / rate-limit / network error and is skipped until the printed deadline
  (stored in `scripts/.bailian_asr_state.json`). Not an error by itself: the
  pool moved on. Delete the state file to retry every model immediately.
- **`skipped for this file only: audio duration … over service process (300s)`**
  — the sync flash model handles ≤300 s of audio; the async filetrans model in
  the same pool takes long recordings, so nothing needs fixing. This is per
  file and does not bench the model.
- **`Bailian ASR: no API key … falling back to the 'bl' CLI`** — neither
  `DASHSCOPE_API_KEY` / `BAILIAN_ASR_API_KEY` nor an Aliyun entry in the OpenCode
  config was found, so the CLI transport is used. Set the env var (or
  `BAILIAN_ASR_USE_CLI=1` to silence the search deliberately).
- **`Bailian CLI 'bl' not found on PATH`** — only raised in CLI mode
  (`BAILIAN_ASR_USE_CLI=1`, or no key found): install the CLI + `bl auth login`,
  or set `BAILIAN_ASR_BIN` / `BAILIAN_ASR_ENABLED=0`. The chain falls back to
  the online providers either way. With a `DASHSCOPE_API_KEY` present this never
  happens because direct HTTP is used.
- **`HTTP 413` from StepFun** — the request body is over the gateway's cap.
  Nothing is shrunk or split automatically; the error is reported as-is. Fix by
  trimming the source or re-encoding smaller, then rerun.
- **`audio exceeds ... ASR limits`** — only OpenAI (25 MB / 25 min) and
  SiliconFlow (50 MB / 1 h) declare limits; StepFun is unlimited (`inf`). A
  download at the default 48 kbps mono stays well under all of them, so this
  means a file supplied from elsewhere is too big for that provider. The chain
  simply moves on to the next one.
- **Quota reality check** — with whole-file requests, one run = one request
  per file against that provider's key.
- **Bilibili AI 字幕** — filtered by key prefix (`ai-`/`ai_`); if `subs`
  exits non-zero on a Bilibili video it really has no human-uploaded track,
  so the default command's ASR route is the only way.
- **`stdout redirected to a file`** — the transcript is UTF-8 without BOM;
  some readers mis-decode it. Rewrite with `encoding='utf-8-sig'` before
  parsing.
- **`video OCR found no subtitles`** — the engine ran but the srt had no cue:
  the video has no burned-in subtitles inside `OCR_SUBTITLE_AREA` (or they sit
  elsewhere, e.g. top of frame or a mid-screen caption). Widen/move the area
  and retry (the video is cached), or use the default ASR route.
- **`video OCR produced no subtitle file … Last engine output`** — the engine
  itself failed; the message carries its last 25 lines and the full log is
  `scripts/video-ocr-engine.log`. Common causes: `CUDA`/driver errors in the
  log → try the CPU build (`OCR_PADDLE_PACKAGE=` empty, delete
  `tools/vse/.venv/.ocr-env-ready` to force a reinstall); a missing download
  → network. A crashed engine's worker is killed automatically, so GPU memory
  is not left occupied.
- **`OCR_MODE=accurate is not supported`** — deliberate: that mode deadlocks
  headless and would take hours (see Video OCR). Use `auto` (default) or
  `fast`, and `--both` when the OCR transcript must not miss lines.
- **OCR transcript is shorter than the video's speech / lines are missing** —
  VideoSubFinder skipped frames with animated captions on screen; the text
  is not recoverable from the srt. Run `--both` and take the missing passages
  from the ASR block.
- **Stray short lines / animated caption text in the OCR transcript** —
  large on-screen captions inside `OCR_SUBTITLE_AREA` are read as subtitles.
  Shrink the area (raise `ymin`) if the subtitles sit lower, or ignore them.
- **`video-subtitle-extractor needs an ASCII path without spaces`** —
  `VIDEO_DOWNLOAD_DIR` or the skill directory contains non-ASCII characters
  or spaces; the engine cannot open such paths. Move the skill / set
  `VIDEO_DOWNLOAD_DIR` to an ASCII path.
- **`--both: … produced no transcript`** — one route failed; the other is
  still printed and saved, but the exit code is 1 because the cross-check is
  incomplete. Fix the failed route (see its own error above) and rerun.
