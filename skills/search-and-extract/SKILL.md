---
name: search-and-extract
description: >
  Web search and content extraction skill spanning Tavily, Exa, Ollama Cloud,
  Jina AI, Parallel Web Systems, Firecrawl, and local SearXNG. Use when the user
  asks to search the web, fetch a page, verify facts, gather citations, or
  extract article text for LLM consumption.
license: MIT
version: "2.1.0"
---

# Search and Extract

A modular CLI for web search and URL content extraction across multiple services. Output is Markdown-formatted text blocks (`\n---\n` separated) intended for LLM consumption. Diagnostics and errors are routed to `stderr` so `stdout` stays a pure data stream, and failures exit non-zero.

## Quick Reference

```bash
cd skills/search-and-extract/scripts

# Search — pick a backend with a --<service> flag (defaults to 10 results)
uv run search-extract.py search --tavily "latest rust release"
uv run search-extract.py search --exa "quantum computing"
uv run search-extract.py search --ollama "open source LLMs"
uv run search-extract.py search --jina "climate news"
uv run search-extract.py search --searxng "news today"

# No --<service> flag? The first available service is used automatically.
uv run search-extract.py search "latest AI news"

# Extract — same flag pattern, takes a single URL
uv run search-extract.py extract --tavily https://example.com
uv run search-extract.py extract --exa https://example.com
uv run search-extract.py extract --ollama https://example.com
uv run search-extract.py extract --jina https://example.com
uv run search-extract.py extract https://example.com   # default to first available
```

---

## Configuration

API keys are read from the process environment or `scripts/.env`. Copy the
example file and fill in the keys you have:

```bash
cp skills/search-and-extract/scripts/.env.example skills/search-and-extract/scripts/.env
```

Set `DISABLE_<SERVICE>=1` (or `true`) in the same file to take a broken or
quota-exhausted service out of rotation.

---

## Service Selection

Pick a backend by passing exactly one `--<service>` flag. If no service flag is
given, the CLI auto-selects the **first available** service (in the order below)
that is enabled and has its required API key set.

| Priority | Service     | `search` | `extract` | Required key        |
| -------- | ----------- | :------: | :-------: | ------------------- |
| 1        | `tavily`    |   yes    |    yes    | `TAVILY_API_KEY`    |
| 2        | `exa`       |   yes    |    yes    | `EXA_API_KEY`       |
| 3        | `ollama`    |   yes    |    yes    | `OLLAMA_API_KEY`    |
| 4        | `jina`      |   yes    |    yes    | key optional        |
| 5        | `searxng`   |   yes    |    no     | none (local server) |
| 6        | `parallel`  |   yes    |    yes    | `PARALLEL_API_KEY`  |
| 7        | `firecrawl` |   yes    |    yes    | key optional        |

> An explicitly selected service must still be available (API key set, not
> disabled via `DISABLE_<SERVICE>`, reachable). Passing more than one
> `--<service>` flag is an error. SearXNG availability is probed against
> `SEARXNG_URL` before it is chosen.

---

## Commands

### `search <query> [--<service>] [--max-results N]`

Search the web. `<query>` is positional; the backend is chosen with a
`--<service>` flag (default: first available). Returns up to `N` results
(default `10`).

| Flag              | Description                            |
| ----------------- | -------------------------------------- |
| `--tavily`        | Tavily API, optional answer prepended  |
| `--exa`           | Exa neural search, returns highlights  |
| `--ollama`        | Ollama Cloud                           |
| `--jina`          | Jina AI, key optional                  |
| `--searxng`       | Local SearXNG instance (search only)   |
| `--parallel`      | Parallel Web Systems, returns excerpts |
| `--firecrawl`     | Firecrawl, key optional                |
| `--max-results N` | Max results to return (default `10`)   |

### `extract <url> [--<service>]`

Extract content from a single URL. `<url>` is positional; the backend is chosen
with a `--<service>` flag (default: first available). All backends take exactly
one URL.

| Flag          | Description                        |
| ------------- | ---------------------------------- |
| `--tavily`    | Tavily, markdown output            |
| `--exa`       | Exa, full text                     |
| `--ollama`    | Ollama Cloud                       |
| `--jina`      | Jina AI                            |
| `--parallel`  | Parallel Web Systems, full content |
| `--firecrawl` | Firecrawl, markdown via scrape     |

---

## Environment Variables

| Variable            | Required | Default                 | Description                             |
| ------------------- | -------- | ----------------------- | --------------------------------------- |
| `TAVILY_API_KEY`    | Yes¹     | —                       | API key for Tavily search/extract       |
| `EXA_API_KEY`       | Yes¹     | —                       | API key for Exa search/extract          |
| `OLLAMA_API_KEY`    | Yes¹     | —                       | API key for Ollama Cloud                |
| `JINA_API_KEY`      | No       | —                       | Optional key for higher Jina rate limit |
| `SEARXNG_URL`       | No       | `http://localhost:8888` | Base URL of local SearXNG instance      |
| `PARALLEL_API_KEY`  | Yes¹     | —                       | API key for Parallel search/extract     |
| `FIRECRAWL_API_KEY` | No       | —                       | Optional key for Firecrawl rate limits  |
| `DISABLE_TAVILY`    | No       | —                       | Set `1` or `true` to skip Tavily        |
| `DISABLE_EXA`       | No       | —                       | Set `1` or `true` to skip Exa           |
| `DISABLE_OLLAMA`    | No       | —                       | Set `1` or `true` to skip Ollama        |
| `DISABLE_JINA`      | No       | —                       | Set `1` or `true` to skip Jina          |
| `DISABLE_SEARXNG`   | No       | —                       | Set `1` or `true` to skip SearXNG       |
| `DISABLE_PARALLEL`  | No       | —                       | Set `1` or `true` to skip Parallel      |
| `DISABLE_FIRECRAWL` | No       | —                       | Set `1` or `true` to skip Firecrawl     |

¹ Required only when that service is used (explicitly or via auto-selection).

---

## Exit Codes

| Code | Meaning                                                      |
| ---- | ------------------------------------------------------------ |
| 0    | Success — results on `stdout`                                |
| 1    | Provider error, unavailable service, or no service available |
| 2    | CLI usage error (unknown flag, invalid arguments)            |

---

## Architecture & Notes

- **Modular Design**: Structured into `providers/` adapters implementing `BaseProvider`, unified under Cyclopts CLI.
- **Pure Streams**: Stdout outputs clean Markdown results; all logs, diagnostics and errors are routed to `stderr` via `loguru`, and failures exit with code 1.
- **Single Source of Truth**: Dependencies and version live in `pyproject.toml` / `scripts/__init__.py` only — the `search-extract.py` shim carries no inline dependency list.
- Run with `uv run search-extract.py ...` (Python `>=3.10`).
