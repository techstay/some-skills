# Jellyfin Renaming

> Part of the `jellyfin-arsenal` skill — stage ② (library ingest). Script: [`scripts/tmdb.py`](../scripts/tmdb.py).

Manually decide and apply Jellyfin-compatible movie and TV show file and directory renames. Treat every rename as a reviewed mapping, not a blind bulk text transformation.

## Core Rules

- When the user gives real filesystem paths and asks to rename media, perform the rename on disk after building and checking a mapping. If the user gives only a list of names or asks for suggestions, return exactly one output filename per input filename, in the same order.
- If a movie, episode, special, subtitle, audio track, version label, or language suffix cannot be identified with confidence, keep the original name.
- **Never delete any file under any circumstance.** Any operation that would remove a file must instead move it to a `Rubbish/` folder inside the affected movie or show folder — no exceptions, not for duplicates, not for noise files. After all operations, remind the user: "Please review the `Rubbish/` folder and delete it manually when you are sure the files inside are no longer needed."
- Do not use generic bulk renaming scripts or paid renaming tools. Normal filesystem operations applying the reviewed mapping are fine.

## Workflow

Naming decisions:

| Step | What to do |
| ---- | ---------- |
| 1. Identify context | Use the movie or series title, year, season, folder name, and surrounding files before deciding a final name. |
| 2. Remove noise | Drop release group, source, codec, resolution, audio channel, CRC/hash, website, and bracketed download tags unless they are needed as movie version labels. |
| 3. Preserve evidence | Keep extensions, subtitle language/flag suffixes, multi-episode ranges, split-part markers, edition/version labels, and meaningful special labels. |
| 4. Match Jellyfin | Prefer official Jellyfin movie and show patterns: movie folders, season folders, SxxExx markers, version labels, external-track suffixes. |
| 5. Refuse guesses | If the input does not contain enough information, output the original filename unchanged. |

Execution requirements (when renaming real directories or files):

| Requirement | Details |
| ----------- | ------- |
| **Plan first** | Before any filesystem operation, output a numbered plan listing every rename, every move-to-Rubbish, and every new directory. Wait for user acknowledgement, then execute step by step. |
| Inventory | List only the target movie/show folder and the files needed for the task. Do not modify unrelated media. |
| Conflict check | Stop before renaming if two sources map to the same target, a target already exists, or a rename would move media outside the intended folder. |
| Directory order | Rename files first, then season folders, then show/movie folders. For nested renames, process deepest paths first. |
| Case-only renames | On case-insensitive filesystems, use a temporary intermediate name before applying a case-only rename. |
| Subtitle pairing | Rename subtitles and external audio after the corresponding video basename is finalized. |
| Stop on ambiguity | If any planned rename is ambiguous or unsafe, do not partially apply that group; report what needs clarification. |
| Invalid characters | Never introduce `<`, `>`, `:`, `"`, `/`, `\`, `|`, `?`, or `*`. |
| Log | Create or append `rename-log.md` in the affected folder after the rename succeeds (see below). |

When only proposing filenames (no execution): output filenames only, one line per input, preserving count, order, and extensions exactly.

## TMDB Helper Script

`scripts/tmdb.py` provides TMDB lookups and NFO/poster generation. Requires
`TMDB_API_KEY` (read access token) in the arsenal `.env`. Run from
`skills/jellyfin-arsenal/scripts/`:

```powershell
uv run tmdb.py search "Movie or Show Title" [--lang zh-CN|en-US|ja-JP] [--limit 5] [--pretty]
uv run tmdb.py movie <tmdb-id> "<movie dir>"          # movie.nfo + poster.jpg + backdrop.jpg
uv run tmdb.py tv <tmdb-id> "<show dir>" [--season 1] # tvshow.nfo + season/episode NFOs + posters
```

- `search` prints JSON records (`id`, `title`, `original_title`, `overview`,
  `release_date`, `media_type`, `vote_average`, `poster_path`). Use them as
  supporting evidence for renaming, not as an automatic rename source — pick
  the result matching surrounding files, release year, original title, and
  media type.
- `movie` / `tv` write NFO files with TMDB ids and download posters into the
  target directory (`--no-images` to skip, `--overwrite-images` to replace).
  Episode NFOs are only generated for video files whose episode number can be
  detected from the filename.

## Jellyfin Movie Rules

| Item | Preferred format | Notes |
| ---- | ---------------- | ----- |
| Movie folder | `Movie Name (year) [providerid-id]` | Each movie gets its own folder. `year` and provider id are optional but improve matching. Examples: `[tmdbid-12345]`, `[imdbid-tt0000000]`. |
| Main movie file | `Movie Name (year) [providerid-id].ext` | Video filename matches the folder name exactly, before the extension. |
| Movie with no year | `Movie Name/Movie Name.ext` | Acceptable, but less reliable for matching. |
| External subtitle or audio | `Movie Name (year).language-or-flags.ext` | Basename matches the movie video basename (see Subtitle Matching below). |
| Disc folders | `VIDEO_TS` or `BDMV` inside the movie folder | Supported for movies and music videos, but not for multiple versions, parts, or external tracks. |
| Disc images | `.iso` and similar | May work but unsupported. Prefer remuxing to `mkv` or extracting to `VIDEO_TS`/`BDMV`. |

### Movie Versions

Multiple versions of the same movie may live in one movie folder only when
every version filename begins with the parent folder name exactly, then
` - ` (space, hyphen, space — the hyphen is required), then a user-defined
label (`2160p`, `1080p`, `Directors Cut`, `[Extended Cut]`, …). Do not use
periods or commas as the separator; without a label Jellyfin may treat files
as separate movies.

```text
Movie (2021) [imdbid-tt12801262]/
Movie (2021) [imdbid-tt12801262] - 2160p.mp4
Movie (2021) [imdbid-tt12801262] - 1080p.mp4
Movie (2021) [imdbid-tt12801262] - Directors Cut.mp4
```

### 3D Movies

Preserve 3D tags when present. The first 3D tag must be `3D`, combined with one
supported format tag: `hsbs`, `fsbs`, `htab`, `ftab`, or `mvc` (multiview).
Separators between `3D` and the format tag are flexible (`Awesome 3D Movie
(2022).3D.FTAB.mp4`, `…_3D_htab.mp4`, `…-3d-hsbs.mp4`, `… - 3D_FTAB.mp4`).

### Multi-Part Movies

For one movie split across multiple files, preserve part markers:

```text
Movie Name (2010)/
Movie Name-cd1.mkv
Movie Name-cd2.mkv
```

Supported part types: `cd`, `dvd`, `part`, `pt`, `disc`, `disk`. Separators
between type and number: space, `.`, `-`, `_`, or none; numbers may be digits
or letters `a`–`d`. Do not combine multi-part naming with version naming.

## Jellyfin TV Show Rules

| Item | Preferred format | Notes |
| ---- | ---------------- | ----- |
| Series folder | `Series Name (year) [providerid-id]` | `year` and provider id optional but improve matching. |
| Season folder | `Season 01` | Officially `Season *`; do not abbreviate to `S01` or `SE01`. Zero-padding recommended. |
| Regular episode | `Series Name S01E01.ext` | Title may be appended: `Series Name S01E01 Episode Title.ext`. |
| Multi-episode file | `Series Name S01E01-E02.ext` | Shown as one entry with metadata from multiple episodes. Prefer split files when possible. |
| Split same episode | `Series Name S02E03 Part 1.ext`, `… Part 2.ext` | Only when one episode is split across multiple files. |
| Specials with provider metadata | `Season 00/Series Name S00E01.ext` | Special numbering varies by provider. Verify before assigning numbers. |
| Specials without provider metadata | `Season 00/Descriptive Special Name.ext` | Prefer a descriptive name over a guessed `S00E##`. |

### Episode Renaming

| Situation | Output |
| --------- | ------ |
| Single regular episode | `Series Name S01E01.ext` |
| Consecutive combined episodes | `Series Name S01E07-E08.ext` |
| Existing correct `SxxExx` | Keep the episode marker; only remove obvious noise if the user asked for cleanup. |
| Absolute anime numbering only | Convert only if the season/episode mapping is clear from context or metadata; otherwise keep original. |
| No reliable episode marker | Keep original filename. |

Do not invent episode titles. Include titles only when already clear and useful.

### Anime Specials, OP, ED, OVA, OAD

Anime downloads often label extras as `OP`, `NCOP`, `ED`, `NCED`, `SP`, `OVA`,
or `OAD`:

| Case | Jellyfin-safe choice |
| ---- | -------------------- |
| Metadata provider has a matching special number | `Season 00/Series Name S00E##.ext`. |
| No known provider special number | Descriptive filename in `Season 00`, such as `NCOP 01.ext` or `OVA 01.ext`. |
| User specifically wants suffix-style extras | Jellyfin extra suffixes (`-extra`, `-clip`, `-featurette`, `.trailer`) only when appropriate. |

Keep the original special type label when it matters. Do not force every OP/ED/OVA into a guessed `S00E##`.

## Subtitle and Audio Matching

External subtitles and audio tracks share the exact video basename, then add
dot-separated language, title, or flag parts before the extension.

```text
Film (1986).mkv
Film (1986).default.en.forced.ass
Series Name S01E01.mkv
Series Name S01E01.ja.ass
Series Name S01E01.commentary.ja.aac
```

Supported flags: `default`, `forced`, `foreign`, `sdh`, `cc`, `hi` (multiple
parts dot-separated).

| Rule | Behavior |
| ---- | -------- |
| Subtitle clearly matches one video | Rename subtitle basename to the video basename and keep language/flag suffixes. |
| Subtitle extensions (`.ass`, `.ssa`, `.srt`, `.vtt`, …) | Preserve exactly. |
| Language suffixes (`.sc`, `.tc`, `.chs`, `.cht`, `.ja`, `.en`, `.en_us`, …) | Preserve unless the user asks to normalize language codes. |
| Multiple possible video matches | Keep the subtitle filename unchanged. |
| List order | Return outputs in the exact order provided by the user. |

## Extras Reference

Jellyfin recognizes extras by folder, exact filename, or suffix:

- **Extra folders**: `behind the scenes`, `deleted scenes`, `interviews`,
  `scenes`, `samples`, `shorts`, `featurettes`, `clips`, `other`, `extras`,
  `trailers`, `theme-music`, `backdrops`.
- **Exact filenames**: `trailer.ext`, `sample.ext`.
- **Extra suffixes**: `-trailer`, `.trailer`, `_trailer`, ` trailer`,
  `-sample`, `.sample`, `_sample`, ` sample`, `-scene`, `-clip`, `-interview`,
  `-behindthescenes`, `-deleted`, `-deletedscene`, `-featurette`, `-short`,
  `-other`, `-extra`.

Use extras only when the file is truly supplemental. Do not turn normal show
specials or OVAs into extras if the metadata provider lists them as episodes.

## Movie Images

Jellyfin recognizes local artwork inside the movie folder; local files take
priority over online providers.

**Generic filenames** (preferred, survive folder renames):

| Type | Filenames |
| ---- | --------- |
| Primary (poster) | `poster.jpg`, `folder.jpg`, `cover.jpg` |
| Backdrop (fanart) | `backdrop.jpg`, `backdrop.webp`; additional ones `backdrop-1.jpg`, `backdrop-2.jpg`, … |
| Logo | `logo.png`, `logo.svg` |
| Banner | `banner.jpg` |
| Thumb | `thumb.jpg` |
| Art (clearart) | `art.png` |
| Disc | `disc.png`, `disc.jpg` |

**Media-prefixed filenames** (`<video-basename>-poster.jpg`, `…-backdrop.jpg`,
`…-logo.png`, `…-banner.jpg`, `…-thumb.jpg`) — use only when multiple image
sets must coexist; these must be renamed to match a renamed video basename.

Formats: `.jpg`, `.jpeg`, `.png`, `.webp`, `.gif`, `.bmp`, `.tbn`. Prefer
`.jpg` for photos, `.png` for transparent logos/clearart. After adding images
to an existing folder, run a library scan or Refresh Metadata. Never discard
existing local artwork unless the user explicitly requests it.

## Rename Log

After all renames for a movie or show, create `rename-log.md` in that folder
(append a new dated section if it already exists — do not overwrite history):

```markdown
# Rename Log

- Media: Movie or Series Name (year)
- Date: YYYY-MM-DD
- Scope: movie, season, show, subtitles, or mixed

| Original filename | New filename | Notes |
| ----------------- | ------------ | ----- |
| Original.Name.1080p.x265.mkv | Movie Name (2020).mkv | Removed release noise. |
```

Record every rename (directories, video, subtitle, audio, NFO, and relevant
extra files) with relative paths from the affected folder. Note files reviewed
but left unchanged, and why.

## Common Corrections

| Problem | Prefer |
| ------- | ------ |
| `Movie.Name.2020.1080p.x265.mkv` | `Movie Name (2020).mkv` |
| `Movie Name (2020) 4K.mkv` | `Movie Name (2020) - 4K.mkv` (version label) |
| `Movie Name (2020).Directors.Cut.mkv` | `Movie Name (2020) - Directors Cut.mkv` |
| Version filename not starting with folder name | Exact folder name + ` - Version Label`. |
| `Season S01/` or `S01/` | `Season 01/` |
| `Show S1E1.mkv` | `Show S01E01.mkv` |
| `Show 01.mkv` with known season | `Show S01E01.mkv` |
| `Show S01 E01.mkv` | `Show S01E01.mkv` |
| `Show S01E01 [1080p][x265][AAC].mkv` | `Show S01E01.mkv` |
| `subtitle.ass` for a known video | `Show S01E01.ass` or `Movie Name (2020).ass` |
| Guessed special number | Keep descriptive name or original filename until verified. |

## Quality Checklist

- Output line count equals input line count (propose-only mode).
- Every extension preserved.
- Movie files match their movie folder basename unless versions, 3D variants, or multi-part files.
- Version files start with the exact folder name and use ` - ` before the label.
- Subtitle language, title, and flag suffixes preserved.
- Multi-episode and multi-part ranges still represented.
- No guessed episode, special, movie year, or provider id introduced.
- Season folders are `Season *`, preferably `Season 01`.
- `rename-log.md` created or appended after the full rename.
