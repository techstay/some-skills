---
name: rss-news
description: >
  RSS news aggregation skill. Fetches news by category from configured RSS
  sources and outputs each article as a `[date] title` + summary block.
  Suitable for getting news updates, RSS feed subscriptions, blog or site
  updates, news source aggregation, and browsing news by category. The script
  ships with local caching (default 4 hours, adjustable) and by default only
  shows news from the last 24 hours, with filtering by category and time
  window. Also includes blog-fetch: latest posts, keyword search, and
  full-text extraction from HN's most popular 2025 blogs.
license: MIT
version: "1.5.0"
---

# RSS News

Fetches news from RSS sources by category as defined in `news-source.json`, deduplicates articles by normalized title across sources, and outputs each article as a `[date] title` + summary block followed by a total count.

Also ships `blog-fetch.py`, which reads `blog-source.json` (the 92 blogs from the [HN Popularity Contest 2025](https://refactoringenglish.com/tools/hn-popularity/)) and supports listing the latest posts, keyword search, and `--full` full-text extraction for AI summarization.

Both scripts share `scripts/rss_core.py` (feed models, conditional-fetch caching, display helpers) and use separate cache files.

## Quick Reference

```bash
cd skills/rss-news/scripts

# --- rss-fetch.py: news by category ---

# Without -c, all available categories are fetched by default
uv run rss-fetch.py

# Single category
uv run rss-fetch.py -c politics
uv run rss-fetch.py -c technology

# Multiple categories (comma-separated)
uv run rss-fetch.py -c politics,technology

# Only news from the last 48 hours (default 24, 0 means no time limit)
uv run rss-fetch.py -c politics --within-hours 48
uv run rss-fetch.py -c sports --within-hours 0

# Only refresh the cache, no news output (useful for warming cache)
uv run rss-fetch.py --fetch-only

# --- blog-fetch.py: HN popular blogs ---

# Latest posts (default: last 24 hours)
uv run blog-fetch.py

# Keyword search in titles and summaries (all cached posts)
uv run blog-fetch.py -k rust --within-hours 0

# Full text of the 3 newest posts, extracted as Markdown for AI reading
uv run blog-fetch.py --full --limit 3

# Keyword search + full text of the matches
uv run blog-fetch.py -k python --full --limit 2

# Only refresh the blog cache
uv run blog-fetch.py --fetch-only
```

---

## Command Options (rss-fetch.py)

| Option                     | Default        | Description                                                                                                                                                                                                                                                                                                      |
| -------------------------- | -------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `-c, --category`           | All categories | Categories to output, comma-separated, e.g. `-c politics,technology`. If omitted, outputs all available categories.                                                                                                                                                                                              |
| `--refetch-interval-hours` | `4`            | Cache freshness threshold. Skips fetching when the cache exists and is younger than this many hours.                                                                                                                                                                                                             |
| `--within-hours`           | `24`           | Only show news published within this many hours. `0` means no limit, showing all cached news.                                                                                                                                                                                                                    |
| `--fetch-only`             | Off            | Only refresh the cache; do not output any news. Prints one status line to stdout on completion (`Fetch-only: news fetched successfully, cache refreshed.` or `Fetch-only: cache is fresh, no fetch needed.`). Respects `--refetch-interval-hours`; combine with `--refetch-interval-hours 0` to force a refresh. |
| `--debug`                  | Off            | Enables DEBUG-level logging on stderr, outputting fetch and cache details.                                                                                                                                                                                                                                       |
| `-h, --help`               | —              | Show help.                                                                                                                                                                                                                                                                                                       |
| `--version`                | —              | Show version.                                                                                                                                                                                                                                                                                                    |

## Command Options (blog-fetch.py)

| Option                     | Default | Description                                                                                                                                        |
| -------------------------- | ------- | -------------------------------------------------------------------------------------------------------------------------------------------------- |
| `-k, --keyword`            | Off     | Case-insensitive keyword matched against post titles and summaries. Without it, the latest posts are shown.                                        |
| `--full`                   | Off     | Download each shown post's article page and output the extracted full text (Markdown) for AI reading. Defaults to 5 posts unless `--limit` is set. |
| `--limit`                  | `0`     | Limit the number of posts shown. `0` means no limit.                                                                                               |
| `--within-hours`           | `24`    | Only show posts published within this many hours. `0` searches all cached posts.                                                                   |
| `--refetch-interval-hours` | `4`     | Cache freshness threshold for `output/blog_output.json`.                                                                                           |
| `--fetch-only`             | Off     | Only refresh the blog cache; prints one status line to stdout.                                                                                     |
| `--debug`                  | Off     | Enables DEBUG-level logging on stderr.                                                                                                             |
| `-h, --help`               | —       | Show help.                                                                                                                                         |
| `--version`                | —       | Show version.                                                                                                                                      |

---

## Key Rules & Concurrency

| Rule                                        | Description                                                                                                                              |
| ------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------- |
| Use `-c` to select categories, omit for all | Category names are listed in the table below; comma-separate for multiple selections (rss-fetch.py only).                                |
| Output directory                            | rss-fetch cache: `output/rss_output.json`; blog-fetch cache: `output/blog_output.json`.                                                  |
| Cross-process concurrency protection        | Each script is guarded by its own lock (`output/.rss_fetch.lock` / `output/.blog_fetch.lock`) with double-checked locking.               |
| Cache is managed automatically              | Caches skip fetching if younger than `--refetch-interval-hours`; auto-refresh fully when stale or missing.                               |
| Use `--within-hours` to control time range  | Defaults to showing only items from the last 24 hours; pass `0` to show all.                                                             |
| Use `--fetch-only` to warm the cache        | Refreshes the cache without producing any output; respects `--refetch-interval-hours` for freshness gating.                              |
| Pure data stream                            | Output text on stdout; diagnostic and error logs go to stderr via Loguru.                                                                |
| Fetch failures do not halt execution        | A single source failure is logged and skipped; other sources return normally.                                                            |
| Full-text extraction is best-effort         | Blogs with strict bot protection (e.g. Cloudflare 403s) cannot be downloaded; `--full` prints `(full text unavailable)` for those posts. |

---

## Available Categories

Categories are defined by the script's `Category` enum and map to category names in `news-source.json`:

| Category name (`-c` value) | Maps to `news-source.json` category |
| -------------------------- | ----------------------------------- |
| `china`                    | China News                          |
| `international`            | International News                  |
| `technology`               | Technology                          |
| `finance`                  | Business & Finance                  |
| `politics`                 | Politics                            |
| `sports`                   | Sports                              |
| `science`                  | Science                             |
| `health`                   | Health & Medicine                   |
| `entertainment`            | Entertainment                       |
| `culture`                  | Culture & Education                 |

---

## Output Format

### rss-fetch.py

The script outputs each article as a **`[date] title` + summary block**: the publication timestamp in square brackets followed by the article title on the first line, and the RSS summary text on the next line, blocks separated by a single blank line. A trailing `total n news (synced YYYY-MM-DD HH:MM)` line reports how many articles were shown and when the cache was last synced. Empty/whitespace-only summaries are skipped, and articles with a duplicate normalized title (case-insensitive, whitespace-collapsed) are shown only once across all enabled categories, so syndicated stories do not repeat per source.

```
[2026-10-03 09:12] First article headline
First article's RSS summary text appears here.

[2026-10-02 18:40] Second article headline
Second article's RSS summary text appears here.

total 2 news (synced 2026-10-09 22:40)
```

### blog-fetch.py (list mode)

Same block format with the blog name appended to the headline, sorted newest first:

```
[2026-10-11 09:57] Why have policies even if you aren't going to enforce them much (utcc.utoronto.ca/~cks)
Recently I wrote about how firewalls are porous now ...

total 5 posts (synced 2026-10-11 16:16)
```

### blog-fetch.py (--full mode)

Numbered Markdown sections with metadata headers and the extracted article body between `---` fences, designed for AI agents to read and summarize:

```
## [1] Inside a 1980s filter chip that uses switched capacitors
- blog: righto.com
- date: 2026-10-11 00:40
- link: http://www.righto.com/2026/10/ML10-switched-capacitor-filter.html
- summary: Sometimes it's easier to identify an IC with a microscope ...

---

Sometimes it's easier to identify an IC with a microscope. While sorting ...
(full Markdown article text)

---
```

Field descriptions:

| Field     | Meaning                                                                                                                                                                                                                             |
| --------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `date`    | Publication time as `[YYYY-MM-DD HH:MM]` in the `Asia/Shanghai` timezone, parsed from the stored ISO timestamp. If the timestamp cannot be parsed the raw prefix is used instead; if it is entirely missing the bracket is omitted. |
| `title`   | The article title, printed on the first line of each block after the timestamp                                                                                                                                                      |
| `summary` | The RSS summary/description text of each article, HTML-stripped, on the line after the title                                                                                                                                        |
| `blog`    | blog-fetch only: the source blog's display name from `blog-source.json`                                                                                                                                                             |
| `link`    | blog-fetch `--full` only: the canonical article URL used for full-text extraction                                                                                                                                                   |
| `synced`  | Cache last-sync time rendered the same way as `date`, from the cache's `last_sync` field                                                                                                                                            |

---

## Caching & Concurrency

- rss-fetch cache file: `output/rss_output.json`, lock: `output/.rss_fetch.lock`
- blog-fetch cache file: `output/blog_output.json`, lock: `output/.blog_fetch.lock`, sources: `blog-source.json` (92 feeds, single `HN Popular Blogs` category)
- Fetching uses HTTP `etag` / `modified` conditional requests; when a source returns 304, cached news is preserved and not wiped.
- A source that answers with a valid but empty feed (rate limit, misconfiguration) keeps its previously cached items instead of being wiped.
- `last_sync` must reach `--refetch-interval-hours` (default 4 hours) before refetching.
- Force refresh: `uv run rss-fetch.py --refetch-interval-hours 0` (same for blog-fetch.py).

---

## Implementation Notes

- Timestamps are stored as `ZonedDateTime.format_iso()` strings in `Asia/Shanghai`, e.g. `2026-10-03T01:43:35.8791727+08:00[Asia/Shanghai]`. Both `Instant.parse_iso()` and `ZonedDateTime.parse_iso()` round-trip this form.
- `whenever>=0.10.5` has **no** `ZonedDateTime.strftime()` and **no** `format_common_iso()` — only `format_iso()` without a `timespec` argument. To render `YYYY-MM-DD HH:MM`, slice `format_iso()` output (`local[:10]` + `local[11:16]`), as `format_published()` does.
- Feeds that omit a parseable publish date, or whose date fails to convert, fall back to "now" at fetch time. A `WARNING` line naming the article title is logged in that case, so you can spot bogus timestamps. In practice almost all sources ship `pubDate`/`published`, so timestamps are real.
- Cache restore matches sources by `url`, never by `name`: source configs deliberately reuse display names across feeds (e.g. two "CNBC" feeds), and name-based matching would cross-wire their `etag`/`news`.
- All timestamps are stored and displayed in a single `TIMEZONE` constant (`Asia/Shanghai`).
- `whenever>=0.10.5` has **no** `Instant.from_utc_timestamp()`. Convert a `time.struct_time` with `calendar.timegm()` then `Instant.from_timestamp(ts)` — the wrong name raises `AttributeError` and silently degrades every timestamp to fetch time.
- `blog-fetch.py --full` uses `trafilatura` (download + main-text extraction to Markdown). The download is retried once after a 2s delay because blogs often rate-limit requests right after a feed crawl; sites with strict bot protection still fail and render as `(full text unavailable)`.
- blog-fetch sorts posts newest-first by parsed timestamp (`Instant.timestamp()`); unparseable timestamps sort last.
