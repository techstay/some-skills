# Subtitle Translate

> Part of the `jellyfin-arsenal` skill — stage ④ (subtitling).
> Script: [`scripts/subtitle_translate.py`](../scripts/subtitle_translate.py).

Agent-native CLI for translating, proofreading, and formatting SRT subtitles
into Jellyfin-ready bilingual or Chinese subtitles. Designed for the AI agent
to drive directly with its own LLM reasoning — **no external API keys or
third-party translation endpoints required**.

## Lifecycle

```text
export -> agent loop (translate each chunk) -> verify -> apply -> clean
```

The agent exports timestamp-free chunk text, translates each chunk while a
dynamic glossary accumulates character names and recurring terms, verifies
1-to-1 cue parity, then the CLI re-assembles with millisecond-accurate
timestamps and Jellyfin naming.

## Commands

Run from `skills/jellyfin-arsenal/scripts/`:

```powershell
uv run subtitle_translate.py export <source.srt> [-w <work_dir>] [-c 35] [-d Key=Value]
uv run subtitle_translate.py status <work_dir>       # chunk/cue progress + glossary
uv run subtitle_translate.py verify <work_dir>       # pre-assembly 1-to-1 cue check
uv run subtitle_translate.py apply <source.srt> <work_dir> [-m bilingual|zh-only|en-only] [-o out.srt]
uv run subtitle_translate.py patch <srt> -r Old=New  # batch find-and-replace
uv run subtitle_translate.py clean <work_dir>        # remove work directory
```

Use `uv run subtitle_translate.py --help` for exact argument names and flags.
If `-w/--work-dir` is omitted, `export` creates `.sub_work_<stem>/` next to the
source SRT; the agent then writes `chunk_NNN_trans.txt` files there.

## Features

- **Agent-native**: the executing AI agent is the translation engine; zero
  third-party scraping, zero API keys.
- **Dynamic glossary evolution**: recurring terms and names stay consistent
  across chunks (`glossary.json` in the work dir).
- **1-to-1 cue parity verification**: strict index validation before assembly
  prevents missing cues or timestamp drift.
- **Jellyfin naming standard**: outputs `<basename>.zh.default.srt` (plus a
  legacy `<basename>.chs.default.srt` copy, disable with `--no-create-chs-copy`).
