---
name: lyrics-fetcher
description: >
  Fetch song lyrics from multiple sources — Genius, LRCLIB, NetEase Cloud
  Music, and QQ Music — with automatic fallback. Search a single song, an
  artist's catalog, or a full album, and print lyrics as title + lyrics
  blocks. Use when the user asks for lyrics, song words, fetch/search a
  song's lyrics, get all lyrics by an artist, or pull an album's lyrics.
  Supports plain and time-synced (LRC) output, translated lyrics, txt/json
  formats, and optional file saving.
license: MIT
version: "2.0.0"
---

# Lyrics Fetcher

Fetches lyrics from four pluggable sources. The `song` subcommand walks a
fallback chain until a match is found; `artist` and `album` use Genius's
rich catalog search. Each result is normalized to plain lyrics, with
time-synced LRC, translation, and romanization kept when the source
provides them. Diagnostics go to `stderr` via `loguru`.

## Sources

| Source    | Coverage                                    | Auth                | Notes                                             |
| --------- | ------------------------------------------- | ------------------- | ------------------------------------------------- |
| `genius`  | English songs, annotations                  | Genius access token | Also powers `artist` / `album`                    |
| `lrclib`  | J-pop, anime, game, VOCALOID (crowdsourced) | None                | Plain + synced LRC; records may be romanized      |
| `netease` | Chinese, J-pop, ACG                         | None (anonymous)    | Original + translation + romaji; unofficial weapi |
| `qq`      | Chinese, J-pop (supplementary)              | None                | Original + translation; unofficial JSON endpoints |

`--source auto` (the default) returns the first hit, walking a
language-aware fallback chain:

- Latin titles: `genius -> lrclib -> netease -> qq`
- CJK titles/artists (kana, han, hangul): `qq -> netease -> lrclib -> genius`

Matching is title-first: the song title decides whether lyrics are
accurate; the artist hint is a soft tiebreaker, so a same-title version
with different credit is still accepted. Genius hits are validated the
same way — an irrelevant "closest" result is rejected instead of
returned. If `GENIUS_ACCESS_TOKEN` is unset, genius is skipped with a
warning instead of failing.

## Setup

Only the Genius source needs credentials:

1. Register a free account at <https://genius.com/api-clients> and create a client to obtain an `access_token`.
2. Copy `scripts/.env.example` to `scripts/.env`.
3. Fill in `GENIUS_ACCESS_TOKEN`.
4. `.env` is gitignored and never committed.

The other three sources work out of the box.

## Quick Reference

```bash
cd skills/lyrics-fetcher/scripts

# Single song — auto source (genius -> lrclib -> netease -> qq)
uv run lyrics_fetch.py song "Bohemian Rhapsody" "Queen"

# Force a specific source
uv run lyrics_fetch.py song "千本桜" -a "初音ミク" --source lrclib
uv run lyrics_fetch.py song "晴天" -a "周杰伦" --source netease

# Time-synced LRC output (falls back to plain if unavailable)
uv run lyrics_fetch.py song "千本桜" "初音ミク" --source netease --synced

# Append translated lyrics after the original
uv run lyrics_fetch.py song "千本桜" "初音ミク" --source netease --translation

# Output as JSON (includes album/source/synced/translation when available)
uv run lyrics_fetch.py song "To You" "Andy Shauf" -f json

# Save to output/<Title> - <Artist>.<format>
uv run lyrics_fetch.py song "To You" "Andy Shauf" --save

# Artist / album (Genius only)
uv run lyrics_fetch.py artist "The Beatles" --max-songs 5
uv run lyrics_fetch.py album "The Party" -a "Andy Shauf"
```

---

## Subcommands & Options

### `song <title> [artist]`

Search for a single song across the configured sources and print its lyrics.

| Parameter / Option                         | Description                                                              |
| ------------------------------------------ | ------------------------------------------------------------------------ |
| `title`                                    | Song title to search for (positional, required)                          |
| `artist` / `-a, --artist`                  | Artist name hint (optional, improves match accuracy)                     |
| `--source {auto,genius,lrclib,netease,qq}` | Source selection; `auto` walks the fallback chain (default)              |
| `--synced`                                 | Output time-synced LRC lyrics when the source provides them              |
| `--translation`                            | Append translated lyrics after the original (when available)             |
| `-k, --keep-headers`                       | Keep `[Chorus]`-style section headers (genius only; stripped by default) |
| `--excluded-terms`                         | Skip songs whose titles contain these terms (genius only, e.g. `(Live)`) |
| `-f, --format {txt,json}`                  | Output format: `txt` (default) or `json`                                 |
| `--save`                                   | Save lyrics to `output/<Title> - <Artist>.<format>`                      |

### `artist <name>` (Genius only)

| Option                      | Default | Description                                                     |
| --------------------------- | ------- | --------------------------------------------------------------- |
| `name`                      | —       | Artist name to search for (positional, required)                |
| `--max-songs`               | `10`    | Maximum songs to fetch (`0` fetches the full catalog)           |
| `--sort {title,popularity}` | `title` | Sort order before capping                                       |
| `--include-features`        | `False` | Include tracks where the artist is featured rather than primary |
| `-k, --keep-headers`        | `False` | Keep section headers like `[Chorus]`                            |
| `--excluded-terms`          | —       | Terms that exclude a song if present in title                   |
| `-f, --format {txt,json}`   | `txt`   | Output format                                                   |
| `--save`                    | `False` | Save output to `output/<Artist>.<format>`                       |

### `album <name>` (Genius only)

| Parameter / Option        | Description                                           |
| ------------------------- | ----------------------------------------------------- |
| `name`                    | Album title to search for (positional, required)      |
| `-a, --artist`            | Artist name hint (recommended for common album names) |
| `-k, --keep-headers`      | Keep section headers like `[Chorus]`                  |
| `--excluded-terms`        | Terms that exclude a song if present in title         |
| `-f, --format {txt,json}` | Output format: `txt` (default) or `json`              |
| `--save`                  | Save output to `output/<Album> - <Artist>.<format>`   |

---

## Output Format

### Plain Text (`--format txt`, default)

```
Title - Artist

Line 1 of lyrics
Line 2 of lyrics
...
```

With `--synced`, the body is LRC with timestamps:

```
千本桜 - 黒うさP/初音ミク

[00:32.500]大胆不敵に ハイカラ革命
[00:35.430]磊々落々 反戦国家
...
```

With `--translation`, a translation block is appended:

```
--- translation ---

大胆无畏维新革命
光明磊落反战国家
...
```

The chosen source is logged to `stderr` (e.g. `source: netease`).

### JSON (`--format json`)

```json
{
  "title": "千本桜",
  "artist": "黒うさP/初音ミク",
  "album": "千本桜",
  "source": "netease",
  "lyrics": "大胆不敵に ハイカラ革命\n...",
  "url": "https://music.163.com/song?id=26096272",
  "synced_lyrics": "[00:32.500]大胆不敵に ハイカラ革命\n...",
  "translation": "大胆无畏维新革命\n...",
  "romanization": "..."
}
```

Optional fields (`url`, `synced_lyrics`, `translation`, `romanization`) are
omitted when the source does not provide them.

For `artist` / `album`, the JSON shape is unchanged from previous versions:
an object with `name` (or `title`/`artist`) plus a `songs` array of
`{title, artist, lyrics, url?}`.

---

## Exit Codes

| Code | Meaning                                                       |
| ---- | ------------------------------------------------------------- |
| `0`  | Lyrics found and printed                                      |
| `1`  | No match on any source (auto), or the requested source failed |
| `2`  | `genius` requested explicitly without `GENIUS_ACCESS_TOKEN`   |

## Caching & Rate Limits

No caching — every invocation hits the live APIs. For `artist` with large
catalogs, pass `--save` to persist results instead of re-running.

Source-specific notes:

- **lrclib**: free service without keys — be polite. The client identifies
  itself via `User-Agent`, sleeps between requests, and honors `429` +
  `Retry-After` with one retry.
- **netease / qq**: unofficial endpoints ported from open-source projects;
  they can change or break without notice. In `--source auto` a failing
  source is logged and the chain continues. Note that netease's anonymous
  search ranking can be flooded with covers for mainstream hits (originals
  may be missing); auto mode compensates via qq/lrclib in that case.
- **genius**: honor the API rate limits; the `lyricsgenius` client retries
  transient failures automatically.
