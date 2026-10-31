# Torrent Search

> Part of the `jellyfin-arsenal` skill — stage ① (acquisition).
> Script: [`scripts/torrents.py`](../scripts/torrents.py) (sibling modules: `anime_sources.py`, `page_info.py`).

A CLI wrapper around [`torrent-search-mcp`](https://github.com/philogicae/torrent-search-mcp).
The upstream package scrapes nine trackers in parallel; this skill turns the
Python API into a script-friendly CLI with a readable table, JSON output and
magnet resolution.

## Sources

| Shown as | Good for |
| -------- | -------- |
| `apibay.org` (TPB) | everything, general fallback |
| `1337x.to` | movies, TV, games |
| `nyaa.si` | anime |
| `yts.mx` | movies |
| `eztvx.to` | TV episodes |
| `fitgirl-repacks.site` | game repacks |
| `subsplease.org` | seasonal anime |
| `bittorrented.com`, `uindex.org` | general |

The `anime` command instead searches the AnimeGarden and AniBT anime indexes,
which return whole-series packs and report no seeder counts (ranked newest-first).

## Commands

Run from `skills/jellyfin-arsenal/scripts/`:

```powershell
uv run torrents.py search "<query>"      # ranked table across every source
uv run torrents.py search "<query>" -s nyaa --min-seeders 3 --json
uv run torrents.py magnet 3              # resolve magnet by rank or torrent id (repeatable)
uv run torrents.py popular               # most popular torrents per source
uv run torrents.py anime "<query>"        # AnimeGarden / AniBT whole-series packs
uv run torrents.py info 3                 # detail-page description for a saved rank
uv run torrents.py sources               # list active torrent sources
```

Every `search` / `popular` / `anime` run saves its results to
`output/last_results.json`, so `magnet 3` and `info 3` resolve by rank.

Once a magnet is resolved, hand it to the qBittorrent download client — see
[qbittorrent.md](qbittorrent.md) for the agent-driven WebUI API workflow.

## Configuration

Environment variables are read from the arsenal root `.env` (see
[`.env.example`](../.env.example)):

| Variable | Purpose |
| -------- | ------- |
| `EXCLUDE_SOURCES` | Comma-separated sources to skip (see `sources` for the active list). Useful when a tracker is unreachable or returns junk. |

## Dependencies

Managed via PEP 723 inline metadata in `torrents.py` (`torrent-search-mcp>=4.4.0`,
`httpx`). Per-source failures never halt the whole search; results are ranked by
seeder count (anime sources excluded, since they report none).
