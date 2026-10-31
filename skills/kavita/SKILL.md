---
name: kavita
description: >
  Read, write, and fetch ebook metadata (title, author, series, volume/index)
  for PDF and EPUB files so Kavita's scanner groups them correctly. Writes
  Calibre-style `calibre:series` / `calibre:series_index` fields that Kavita
  reads natively, with no Calibre installation required. The `fetch` subcommand
  pulls metadata from Open Library (no key) or Hardcover (GraphQL, needs a free
  token) by ISBN or title, then can write it straight into the file. Use when
  the user wants to inspect or fix ebook metadata, look up a book's info online,
  set a book's series/volume, prepare PDF/EPUB for a Kavita media server, or
  troubleshoot Kavita library grouping.
license: MIT
version: "0.2.1"
---

# Kavita Ebook Metadata

A standalone CLI to read, write, and **fetch** **PDF / EPUB metadata** in a way
that [Kavita](https://www.kavitareader.com/) understands natively.

## Why this exists

Kavita's scanner resolves series/volume from **embedded metadata first**, then
file name, then folder name. For PDF/EPUB it follows the **Calibre metadata
convention**: the custom fields `calibre:series` and `calibre:series_index`
carry the series name and volume number. If those fields are missing, books
fall into the _Specials_ tab or show as "Volume 0".

Installing the full Calibre GUI just to tag a few books is overkill. This
script writes exactly those fields (plus `title` / `author`) using `pikepdf`
for PDF and the EPUB OPF for EPUB — no Calibre dependency, MIT licensed. It is
a clean-room reimplementation; it only mirrors the metadata _format_ Calibre
and Kavita use, not their code.

The `fetch` subcommand goes one step further: it looks a book up on a public
source (Hardcover, Open Library, **Google Books**, or the **中国国家图书馆 OPAC**)
and can write the result into the file in a single command — no manual
copy/paste of series names.

## Setup

Dependencies are managed with `uv`. From anywhere, pointing at the skill:

```bash
uv run scripts/ebook_meta.py read "/path/to/book.pdf"
```

`uv` auto-installs `pikepdf` from `pyproject.toml`. **No API keys, no `.env`
are needed for `read`, `write`, `fetch --source openlibrary`, or
`fetch --source nlc`.**

### Hardcover API key (only for `fetch --source hardcover`)

[Hardcover](https://hardcover.app/) is a free, open-ish GraphQL book database
with first-class **series + volume** data — ideal for Kavita grouping. Get a
token at **https://hardcover.app/settings → API**, then put it in a `.env` file
at the skill root (`some-skills/skills/kavita/.env`):

```
HARDCOVER_API_KEY=your_token_here
```

The script also honors the `HARDCOVER_API_KEY` **environment variable**
(used first if set). `.env` is read from: `--env <path>` → the skill-root
`.env` → `<skill>/scripts/.env`, whichever exists first.

### Google Books API key (recommended for `--source googlebooks` / Chinese books)

[Google Books](https://developers.google.com/books) is free and has the best
**Chinese-book coverage** of the online sources. It returns title / authors /
publisher / publish date / ISBN / description / categories. Without a key the
public endpoint is heavily rate-limited (**HTTP 429**), so get a free key at
**https://console.cloud.google.com/apis/library/books.googleapis.com** and add
it to the same `.env`:

```
GOOGLE_BOOKS_API_KEY=your_key_here
```

### 中国国家图书馆 NLC OPAC (`--source nlc`)

Free and **no key**, but it is session-based **HTML scraping** of the OPAC at
`http://opac.nlc.cn/F` (mirrors the [NLCISBNPlugin](https://github.com/DoiiarX/NLCISBNPlugin)
flow), so treat it as best-effort. The site is frequently **unreachable outside
mainland China** — if you get an empty result, the OPAC probably isn't
reachable from your network. NLC uniquely provides the **中图分类号** (CLC
classification) and authoritative Chinese bibliographic data. Because it can be
slow, it is **not** included in the `auto` chain — pass `--source nlc`
explicitly.

> ⚠️ The `.env` file holds a **secret token**. Never commit it — keep it out of
> git (a `.gitignore` entry for `.env` is already included in this skill).

## Quick Reference

```bash
# Inspect metadata (human-readable)
uv run scripts/ebook_meta.py read "book.pdf"
uv run scripts/ebook_meta.py read "book.epub" --json

# Set series + volume so Kavita groups it correctly
uv run scripts/ebook_meta.py write "book.pdf" \
    --title "Calculus Lifesaver" \
    --authors "Adrian Banner" \
    --series "Princeton Calculus" \
    --series-index 1

# Multiple authors (separated by ; or ,)
uv run scripts/ebook_meta.py write "book.epub" --authors "Alice; Bob"

# 1. Fetch metadata (queries online and outputs JSON)
uv run scripts/ebook_meta.py fetch "9780441013593"
uv run scripts/ebook_meta.py fetch "Dune"
uv run scripts/ebook_meta.py fetch "小岛经济学" --source googlebooks
uv run scripts/ebook_meta.py fetch "小岛经济学" --source nlc

# 2. Pipe fetch result directly into apply
uv run scripts/ebook_meta.py fetch "9780441013593" | uv run scripts/ebook_meta.py apply "book.epub"

# 3. Apply custom JSON metadata string or file
uv run scripts/ebook_meta.py apply "book.epub" --meta '{"title": "Dune", "series": "Dune", "series_index": 1}'
uv run scripts/ebook_meta.py apply "book.epub" --meta-file "metadata.json"
```

## Fields

| Field          | PDF key                 | EPUB location                        | Meaning                  |
| -------------- | ----------------------- | ------------------------------------ | ------------------------ |
| `title`        | `/Title`                | `dc:title`                           | Book title               |
| `authors`      | `/Author`               | `dc:creator`                         | Author(s)                |
| `series`       | `/calibre:series`       | `<meta name="calibre:series">`       | Series name              |
| `series_index` | `/calibre:series_index` | `<meta name="calibre:series_index">` | Volume number (float)    |
| `summary`      | `/Subject`              | `dc:description`                     | Synopsis / description   |
| `tags`         | `/Keywords`             | `dc:subject` (multiple)              | Genres / mood / tags     |
| `publisher`    | `/Publisher`            | `dc:publisher`                       | Publisher name           |
| `publish_date` | `/CreationDate`         | `dc:date`                            | Release date / year      |
| `language`     | `/Language`             | `dc:language`                        | Language code (e.g. eng) |
| `isbn`         | `/ISBN`                 | `dc:identifier`                      | ISBN identifier          |

## Subcommands

### `read <file> [--json]`

Print the metadata of a PDF/EPUB file. Default is a human-readable table;
`--json` emits structured JSON (handy for piping or agent consumption).

### `write <file> [--title T] [--authors A] [--series S] [--series-index N] [--summary D] [--tags T] [--publisher P] [--publish-date D] [--language L] [--isbn I]`

Manually update one or more metadata fields directly in the target file.

### `fetch <query> [--source ...] [--type ...] [--limit N] [--table] [--env <path>]`

Look up metadata from Hardcover (default), Open Library, Google Books, or the
中国国家图书馆 OPAC and emit structured JSON to stdout.

- **`--source hardcover`** (default): free GraphQL API, uses `HARDCOVER_API_KEY`. Provides first-class **series + volume**, descriptions, genres, and tags. **Automatically falls back to Open Library if key missing or not found.**
- **`--source openlibrary`**: free, **no API key**.
- **`--source googlebooks`**: free; best **Chinese-book coverage**. Strongly recommended to set `GOOGLE_BOOKS_API_KEY` (rate-limited without it).
- **`--source nlc`**: free, **no API key**, HTML-scrapes the Chinese National Library OPAC. Best-effort, often unreachable outside mainland China. Not in `auto`.
- **`--source auto`**: chains `hardcover → openlibrary → googlebooks`.
- **`--table`**: Output as human-readable table instead of JSON.

### `apply <file> [--meta JSON_STRING] [--meta-file JSON_FILE]`

Apply JSON metadata to a PDF or EPUB file.

- Accepts JSON from **standard input (stdin / pipe)**, `--meta` string, or `--meta-file` path.
- Extracts `title`, `authors`, `series`, `series_index`, `summary`, `tags`, `publisher`, `publish_date`, `language`, `isbn` and writes them into the file.

#### Standardized fetch output

| Output field   | Open Library               | Hardcover                                                         | Google Books         | NLC                    |
| -------------- | -------------------------- | ----------------------------------------------------------------- | -------------------- | ---------------------- |
| `title`        | ✅                         | ✅                                                                | ✅                   | ✅ (题名)              |
| `authors`      | ✅                         | ✅ (`author_names`)                                               | ✅                   | ✅ (著者)              |
| `series`       | parsed `series` string     | `series.name` / `series_names`                                    | ✅ (seriesInfo)      | ❌                     |
| `series_index` | parsed `(Book N)`          | `book_series.position` (ISBN direct; title via detail enrichment) | ✅ (volumeNumber)    | ❌                     |
| `summary`      | ✅ (from Work description) | ✅ (`description` / `headline`)                                   | ✅ (description)     | ✅ (内容提要)          |
| `tags`         | ✅ (`subjects`)            | ✅ (`cached_tags` genres & tags)                                  | ✅ (categories)      | ✅ (主题 + 中图分类号) |
| `publisher`    | ✅                         | ✅ (`publisher.name`)                                             | ✅                   | ✅ (出版项)            |
| `publish_date` | ✅ (`publish_date`)        | ✅ (`release_date` / `release_year`)                              | ✅ (`publishedDate`) | ✅ (出版项)            |
| `language`     | ✅                         | ✅                                                                | ✅                   | `zh`                   |
| `rating`       | ❌                         | ✅ (`rating` score)                                               | ✅ (`averageRating`) | ❌                     |
| `isbn`         | ✅                         | ✅                                                                | ✅ (ISBN_13/10)      | ✅                     |
| `cover_url`    | ✅ (Open Library Covers)   | ✅ (Hardcover Assets)                                             | ✅ (imageLinks)      | ❌                     |
| `external_url` | Open Library page          | Hardcover book page                                               | Google Books page    | ❌                     |

## Common pitfalls (❌ vs ✅)

| ❌ Wrong                                               | ✅ Right                                                                                       |
| ------------------------------------------------------ | ---------------------------------------------------------------------------------------------- |
| Rename the file and expect Kavita to group it          | Write `series` + `series_index` metadata; Kavita trusts embedded metadata over filenames       |
| Put the author inside half-width `( )` in the filename | Author belongs in metadata, not the filename — half-width brackets get stripped by the scanner |
| Leave `series_index` blank                             | Set a numeric `series_index` (e.g. `1`) so the book isn't shown as "Volume 0"                  |
| Drop files directly in the Kavita library root         | One series per folder; the library root must contain only folders                              |
| Fetch by title and expect a volume number              | Use `--type isbn` for Hardcover volume data; title search may omit it                          |
| Commit the `.env` with your Hardcover token            | Keep `.env` out of git (a `.gitignore` entry is already included)                              |

## Fallback for unknown books

If `fetch` returns no result or only sparse data (common for rare or technical
titles that Open Library and Hardcover don't index), don't give up. When you
have reliable knowledge about the book, feel free to fill in **`summary`** and
**`tags`** yourself — these two fields are deliberately flexible: a reasonable
synopsis and a handful of relevant genre/topic tags are perfectly fine even if
they aren't sourced from an online database.

Keep the _factual_ fields (`title`, `authors`, `series`, `series_index`,
`isbn`, `publisher`, `publish_date`, `language`) grounded in verified data —
guessing those can mislead Kavita's grouping. Only `summary` and `tags` are
open to your own judgment.

## Kavita library layout (reminder)

```
Library Root
 └── Math
     └── Calculus Lifesaver          # series folder
         └── Calculus Lifesaver.pdf  # tagged with series + index
```

After editing, if Kavita doesn't re-scan, touch a file in the folder (an empty
`.txt`) — Kavita compares modification times by the minute.

See also: the `Kavita路径规范速查.md` note kept in the ebook library for the
full scanner / naming convention reference.
