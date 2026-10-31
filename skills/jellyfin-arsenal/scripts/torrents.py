#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "torrent-search-mcp>=4.4.0",
#     "httpx>=0.28.0",
# ]
# ///

"""CLI front-end for the `torrent-search-mcp` library.

Wraps `TorrentSearchApi` (ThePirateBay, 1337x, Nyaa, YTS, EZTV, FitGirl,
SubsPlease, BitTorrented, UIndex) into a scriptable CLI:

    search   run a query across every source and print a ranked table
    magnet   resolve magnet links by result rank or by torrent id
    popular  list the current most popular torrents per source
    sources  list the active torrent sources

Every `search` / `popular` run saves its results to `output/last_results.json`
so `magnet 3` can resolve a link without re-typing a 60-character id.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import sys
import unicodedata
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx

if TYPE_CHECKING:  # imported lazily: env must be configured before import
    from torrent_search.wrapper.api_client import TorrentSearchApi

import anime_sources  # sibling module: the anime-only sources
import page_info  # sibling module: fetch detail-page descriptions

SKILL_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_FILE = SKILL_ROOT / "output" / "last_results.json"

# Mirror of torrent_search.wrapper.scraper.WEBSITES (upstream v4.4.0).
# Kept local because EXCLUDE_SOURCES is read while the package is imported,
# so the full source list has to be known *before* importing it.
ALL_SOURCES = (
    "nyaa.si",
    "yts.mx",
    "apibay.org",
    "eztvx.to",
    "fitgirl-repacks.site",
    "subsplease.org",
    "bittorrented.com",
    "uindex.org",
    "1337x.to",
)
SOURCE_ALIASES = {
    "nyaa": "nyaa.si",
    "yts": "yts.mx",
    "yts.vg": "yts.mx",
    "tpb": "apibay.org",
    "piratebay": "apibay.org",
    "thepiratebay.org": "apibay.org",
    "eztv": "eztvx.to",
    "fitgirl": "fitgirl-repacks.site",
    "subsplease": "subsplease.org",
    "bittorrented": "bittorrented.com",
    "uindex": "uindex.org",
    "1337x": "1337x.to",
}
SIZE_UNITS = {  # keys match the [kmgt]i?b regex in size_to_bytes
    "kb": 1024,
    "kib": 1024,
    "mb": 1024**2,
    "mib": 1024**2,
    "gb": 1024**3,
    "gib": 1024**3,
    "tb": 1024**4,
    "tib": 1024**4,
}


def load_env_file() -> None:
    """Read KEY=VALUE pairs from the skill's .env without extra dependencies."""
    env_file = SKILL_ROOT / ".env"
    if not env_file.is_file():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def normalize_source(name: str) -> str:
    key = SOURCE_ALIASES.get(name.strip().lower(), name.strip().lower())
    if key not in ALL_SOURCES:
        raise SystemExit(
            f"Unknown source '{name}'. Known: {', '.join(sorted(ALL_SOURCES))}"
        )
    return key


def restrict_sources(wanted: list[str] | None) -> None:
    """Set EXCLUDE_SOURCES before the library is imported."""
    if wanted:
        excluded = set(ALL_SOURCES) - {normalize_source(s) for s in wanted}
        os.environ["EXCLUDE_SOURCES"] = ",".join(sorted(excluded))


def size_to_bytes(size: str) -> int:
    """Parse a human size string ('1.2 GiB', '750MB') into bytes; 0 if unknown."""
    match = re.search(r"([\d.,]+)\s*([kmgt]i?b)", size, re.IGNORECASE)
    if not match:
        return 0
    return int(
        float(match.group(1).replace(",", ".")) * SIZE_UNITS[match.group(2).lower()]
    )


def to_record(torrent: Any, rank: int) -> dict[str, Any]:
    return {
        "rank": rank,
        "id": torrent.id,
        "filename": torrent.filename,
        "size": torrent.size,
        "seeders": torrent.seeders,
        "leechers": torrent.leechers,
        "downloads": torrent.downloads,
        "date": torrent.date,
        "source": torrent.source,
        "uploader": torrent.uploader,
        "page_url": torrent.page_url,
        "magnet_link": torrent.magnet_link,
    }


def sort_records(records: list[dict[str, Any]], by: str) -> list[dict[str, Any]]:
    keys = {
        "peers": lambda r: (r["seeders"] + r["leechers"], r["seeders"]),
        "seeders": lambda r: (r["seeders"], r["leechers"]),
        "size": lambda r: size_to_bytes(r["size"] or ""),
        "date": lambda r: r["date"] or "",
    }
    return sorted(records, key=keys[by], reverse=True)


def print_table(records: list[dict[str, Any]], show_magnet: bool) -> None:
    if not records:
        print("No torrents found.")
        return
    name_width = 58
    header = f"{'#':>3}  {'SE':>5}  {'LE':>5}  {'SIZE':>10}  {'SOURCE':<20}  NAME"
    print(header)
    print("-" * len(header))
    for record in records:
        name = record["filename"]
        if len(name) > name_width:
            name = name[: name_width - 1] + "…"
        print(
            f"{record['rank']:>3}  {record['seeders']:>5}  {record['leechers']:>5}  "
            f"{(record['size'] or '-'):>10}  {(record['source'] or '-'):<20}  {name}"
        )
        if show_magnet:
            print(f"     magnet: {record['magnet_link'] or 'unavailable'}")
    print(f"\n{len(records)} result(s). Get a magnet with: magnet <rank>")


def fit(text: str, width: int) -> str:
    """Pad to `width` display columns; CJK glyphs count double when truncating."""
    limit = width - 1
    out, total = "", 0
    for char in text:
        char_width = 2 if unicodedata.east_asian_width(char) in "WF" else 1
        if total + char_width > limit:
            return out + "…" + " " * max(0, width - total - 1)
        out += char
        total += char_width
    return out + " " * (width - total)


def print_anime_table(records: list[dict[str, Any]], show_magnet: bool) -> None:
    """Table for the anime sources: fansub column instead of peer counts."""
    if not records:
        print("No anime torrents found.")
        return
    header = (
        f"{'#':>3}  {'SIZE':>10}  {fit('DATE', 11)}  "
        f"{fit('FANSUB', 18)}  {fit('SOURCE', 18)}  NAME"
    )
    print(header)
    print("-" * len(header))
    for record in records:
        print(
            f"{record['rank']:>3}  {(record['size'] or '-'):>10}  "
            f"{fit((record['date'] or '-')[:10], 11)}  "
            f"{fit(record['uploader'] or '-', 18)}  "
            f"{fit(record['source'] or '-', 18)}  "
            f"{fit(record['filename'], 70).rstrip()}"
        )
        if show_magnet:
            print(f"     magnet: {record['magnet_link'] or 'unavailable'}")
    print(
        f"\n{len(records)} result(s). Anime sources report no seeder counts, "
        f"so rows are newest-first. Get a magnet with: magnet <rank>"
    )


def save_results(records: list[dict[str, Any]]) -> None:
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_FILE.write_text(
        json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def load_results() -> list[dict[str, Any]]:
    if not OUTPUT_FILE.is_file():
        raise SystemExit(
            f"No saved results at {OUTPUT_FILE}. Run `search` or `popular` first."
        )
    return json.loads(OUTPUT_FILE.read_text(encoding="utf-8"))


async def resolve_magnets(api: TorrentSearchApi, records: list[dict[str, Any]]) -> None:
    """Fill in magnet links from the search cache (no re-scraping)."""
    for record in records:
        if not record["magnet_link"]:
            record["magnet_link"] = await api.get_torrent(record["id"])


def dump(records: list[dict[str, Any]]) -> None:
    print(json.dumps(records, ensure_ascii=False, indent=2))


async def cmd_search(api: TorrentSearchApi, args: argparse.Namespace) -> None:
    torrents = await api.search_torrents(args.query, max_items=args.max_items)
    records = [to_record(t, i + 1) for i, t in enumerate(torrents)]
    if args.min_seeders:
        records = [r for r in records if r["seeders"] >= args.min_seeders]
    if args.magnet:
        await resolve_magnets(api, records)
    records = sort_records(records, args.sort)
    for rank, record in enumerate(records, start=1):
        record["rank"] = rank
    save_results(records)
    if args.json:
        dump(records)
    else:
        print_table(records, show_magnet=args.magnet)


async def cmd_popular(api: TorrentSearchApi, args: argparse.Namespace) -> None:
    torrents = await api.popular_torrents(per_source=args.per_source)
    records = [to_record(t, i + 1) for i, t in enumerate(torrents)]
    if args.magnet:
        await resolve_magnets(api, records)
    save_results(records)
    if args.json:
        dump(records)
    else:
        print_table(records, show_magnet=args.magnet)


async def cmd_anime(api: TorrentSearchApi, args: argparse.Namespace) -> None:
    """Search the anime sources. `api` is unused: they are not upstream sources."""
    records = await anime_sources.search_anime(
        args.query, sources=args.source, max_items=args.max_items
    )
    save_results(records)
    if args.json:
        dump(records)
    else:
        print_anime_table(records, show_magnet=args.magnet)


async def cmd_magnet(api: TorrentSearchApi, args: argparse.Namespace) -> None:
    by_rank = {str(r["rank"]): r for r in load_results()}
    resolved: list[dict[str, str]] = []
    for ref in args.ref:
        record = by_rank.get(ref)
        # Anime sources ship the magnet in the result; upstream ones need resolving.
        magnet = record["magnet_link"] if record else ""
        if not magnet:
            magnet = await api.get_torrent(record["id"] if record else ref)
        resolved.append(
            {
                "ref": ref,
                "filename": record["filename"] if record else ref,
                "magnet_link": magnet or "",
            }
        )
    if args.json:
        dump(resolved)
        return
    for item in resolved:
        print(f"{item['filename']}\n{item['magnet_link'] or '(magnet unavailable)'}\n")


async def cmd_info(api: TorrentSearchApi, args: argparse.Namespace) -> None:
    """Print the description from a result's detail page. `api` is unused."""
    records = load_results()
    by_rank = {str(r["rank"]): r for r in records}
    record = by_rank.get(str(args.rank))
    if not record:
        raise SystemExit(
            f"No result at rank {args.rank}. Run `search` / `anime` first."
        )
    url = record.get("page_url")
    if not url:
        raise SystemExit(f"No detail page for '{record['filename']}'.")

    print(f"{record['filename']}")
    print(f"source: {record['source']}  date: {record['date'] or '-'}")
    print(f"page: {url}\n")

    try:
        description = await page_info.fetch_info(url)
    except httpx.HTTPStatusError as error:
        raise SystemExit(f"Failed to fetch page ({error.response.status_code}).")
    except httpx.HTTPError as error:
        raise SystemExit(f"Failed to fetch page: {error}")

    print(description or "(no description found)")


def cmd_sources(api: TorrentSearchApi, args: argparse.Namespace) -> None:
    sources = api.available_sources()
    if args.json:
        dump(sources)
    else:
        print("\n".join(sources))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="torrents.py", description="Search torrents across public trackers."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    search = sub.add_parser("search", help="search every source for a query")
    search.add_argument("query", help="search keywords (lowercased upstream)")
    search.add_argument("-n", "--max-items", type=int, default=20)
    search.add_argument(
        "-s",
        "--source",
        action="append",
        metavar="NAME",
        help="restrict to a source, repeatable (nyaa, tpb, 1337x, yts, ...)",
    )
    search.add_argument("--min-seeders", type=int, default=0)
    search.add_argument(
        "--sort", choices=["peers", "seeders", "size", "date"], default="peers"
    )
    search.add_argument(
        "--magnet", action="store_true", help="resolve and print magnet links"
    )
    search.add_argument("--json", action="store_true")
    search.set_defaults(func=cmd_search)

    magnet = sub.add_parser("magnet", help="get magnet links by rank or torrent id")
    magnet.add_argument(
        "ref",
        nargs="+",
        help="rank from the last search/popular run, or a full torrent id",
    )
    magnet.add_argument("--json", action="store_true")
    magnet.set_defaults(func=cmd_magnet)

    popular = sub.add_parser("popular", help="most popular torrents per source")
    popular.add_argument("-n", "--per-source", type=int, default=20)
    popular.add_argument(
        "--magnet", action="store_true", help="resolve and print magnet links"
    )
    popular.add_argument("--json", action="store_true")
    popular.set_defaults(func=cmd_popular)

    anime = sub.add_parser(
        "anime", help="search the anime sources (AnimeGarden, AniBT)"
    )
    anime.add_argument("query", help="anime title keywords (Chinese or Japanese)")
    anime.add_argument("-n", "--max-items", type=int, default=20)
    anime.add_argument(
        "-s",
        "--source",
        action="append",
        metavar="NAME",
        help="restrict to an anime source, repeatable (animegarden, anibt)",
    )
    anime.add_argument(
        "--magnet", action="store_true", help="print magnet links inline"
    )
    anime.add_argument("--json", action="store_true")
    anime.set_defaults(func=cmd_anime)

    info = sub.add_parser(
        "info", help="show the description from a result's detail page"
    )
    info.add_argument(
        "rank", type=int, help="rank from the last search/anime/popular run"
    )
    info.set_defaults(func=cmd_info)

    sources = sub.add_parser("sources", help="list active torrent sources")
    sources.add_argument("--json", action="store_true")
    sources.set_defaults(func=cmd_sources)

    return parser


async def amain() -> None:
    args = build_parser().parse_args()
    logging.getLogger("httpx").setLevel(logging.WARNING)  # request logs are noise
    load_env_file()
    if args.command == "search":
        # EXCLUDE_SOURCES only filters the upstream library; `anime` sources are
        # validated separately by anime_sources.search_anime.
        restrict_sources(args.source)
    from torrent_search.wrapper.api_client import TorrentSearchApi

    api = TorrentSearchApi()
    result = args.func(api, args)
    if asyncio.iscoroutine(result):
        await result


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles
    asyncio.run(amain())
