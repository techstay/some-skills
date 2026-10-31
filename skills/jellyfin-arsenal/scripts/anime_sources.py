#!/usr/bin/env python3
"""Anime-specific torrent sources backing the `anime` sub-command.

Two JSON APIs, both scraped from the ani-rss project:

  AnimeGarden  https://api.animes.garden   keyword -> resources in one call
  AniBT        https://anibt.net           keyword -> subjects -> releases

Neither API reports seeder or leecher counts, so every record is emitted with
seeders/leechers set to 0 and results are ranked by publish date instead of the
peer count the general-purpose sources are ranked by.
"""

from __future__ import annotations

import asyncio
import sys
from datetime import UTC, datetime
from typing import Any

import httpx

ANIMEGARDEN_HOST = "https://api.animes.garden"
ANIBT_HOST = "https://anibt.net"

# Identified by public domain, matching the convention of the upstream
# torrent-search-mcp sources table.
ANIME_SOURCES = ("api.animes.garden", "anibt.net")
ANIME_SOURCE_ALIASES = {
    "animegarden": "api.animes.garden",
    "garden": "api.animes.garden",
    "anibt": "anibt.net",
    "ani-bt": "anibt.net",
}

TIMEOUT = 30.0
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
    "Accept": "application/json, text/html;q=0.9",
}

# How many AniBT subjects a keyword query is allowed to expand into. Searching
# a franchise name ("fate", "gundam") otherwise fans out into dozens of API
# calls for results the user is unlikely to want.
MAX_SUBJECTS = 3


def normalize_source(name: str) -> str:
    """Map a user-supplied anime source name to its canonical domain."""
    key = name.strip().lower()
    return ANIME_SOURCE_ALIASES.get(key, key)


def format_size(size: Any) -> str:
    """Render a byte count as '1.2 GiB'; empty string when unknown."""
    if not isinstance(size, (int, float)) or size <= 0:
        return ""
    value = float(size)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if unit == "TiB" or value < 1024:
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.1f} {unit}"
        value /= 1024
    return ""


def clean_date(raw: Any) -> str:
    """Trim an ISO-8601 timestamp to 'YYYY-MM-DD HH:MM:SS' for display."""
    if not isinstance(raw, str) or not raw:
        return ""
    return raw.replace("T", " ").replace("Z", "").split(".")[0].strip()


def clean_timestamp(raw: Any) -> str:
    """Convert AniBT's epoch-millisecond stamps to the same UTC string."""
    if not isinstance(raw, (int, float)) or raw <= 0:
        return ""
    moment = datetime.fromtimestamp(raw / 1000, tz=UTC)
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def make_record(**fields: Any) -> dict[str, Any]:
    """Build a result row shaped like torrents.to_record (rank filled later)."""
    record = {
        "rank": 0,
        "id": "",
        "filename": "",
        "size": "",
        "seeders": 0,
        "leechers": 0,
        "downloads": 0,
        "date": "",
        "source": "",
        "uploader": "",
        "page_url": "",
        "magnet_link": "",
    }
    record.update(fields)
    return record


async def search_animegarden(
    client: httpx.AsyncClient, query: str, limit: int
) -> list[dict[str, Any]]:
    """Query AnimeGarden, which resolves a keyword straight to torrents."""
    response = await client.get(
        f"{ANIMEGARDEN_HOST}/resources",
        params={"search": query, "pageSize": max(1, min(limit, 200))},
    )
    response.raise_for_status()
    resources = response.json().get("resources") or []

    records = []
    for resource in resources[:limit]:
        fansub = resource.get("fansub") or resource.get("publisher") or {}
        records.append(
            make_record(
                id=str(resource.get("id", "")),
                filename=resource.get("title", ""),
                size=format_size(resource.get("size")),
                date=clean_date(resource.get("createdAt")),
                source="api.animes.garden",
                uploader=fansub.get("name") or resource.get("provider", ""),
                page_url=resource.get("href", ""),
                magnet_link=resource.get("magnet", ""),
            )
        )
    return records


def subject_title(anime: dict[str, Any]) -> str:
    """Pick the most readable title out of AniBT's localized title object."""
    title = anime.get("title")
    if isinstance(title, str):
        return title
    if not isinstance(title, dict):
        return ""
    for key in ("chinese", "primary", "romaji", "english", "japanese"):
        if title.get(key):
            return str(title[key])
    return ""


async def search_anibt(
    client: httpx.AsyncClient, query: str, max_subjects: int = MAX_SUBJECTS
) -> list[dict[str, Any]]:
    """Query AniBT in two hops: keyword -> subjects, then subject -> releases.

    Returns every release of the matched subjects; trimming to `max_items`
    happens once the sources are merged, so the newest rows survive.
    """
    response = await client.get(
        f"{ANIBT_HOST}/api/seasons/anime", params={"query": query}
    )
    response.raise_for_status()
    by_weekday = (response.json().get("data") or {}).get("byWeekday") or []

    subjects: list[tuple[str, str]] = []
    for day in by_weekday:
        for anime in day.get("animes") or []:
            bgm_id = anime.get("bgmId")
            if bgm_id:
                subjects.append((str(bgm_id), subject_title(anime)))
    subjects = subjects[:max_subjects]
    if not subjects:
        return []

    responses = await asyncio.gather(
        *[
            client.get(f"{ANIBT_HOST}/api/anime/groups", params={"bgmId": bgm_id})
            for bgm_id, _ in subjects
        ],
        return_exceptions=True,
    )

    records = []
    for (bgm_id, _), group_response in zip(subjects, responses):
        if isinstance(group_response, BaseException):
            print(
                f"warning: AniBT groups for bgmId={bgm_id} failed: {group_response}",
                file=sys.stderr,
            )
            continue
        group_response.raise_for_status()
        groups = (group_response.json().get("data") or {}).get("groups") or []

        for group in groups:
            fansub = group.get("name") or group.get("slug") or ""
            for item in group.get("items") or []:
                records.append(
                    make_record(
                        id=str(item.get("releaseId", "")),
                        filename=item.get("title", ""),
                        size=format_size(item.get("size")),
                        date=clean_timestamp(item.get("publishedAt")),
                        source="anibt.net",
                        uploader=fansub,
                        page_url=f"https://bgm.tv/subject/{bgm_id}",
                        magnet_link=item.get("magnet", ""),
                    )
                )
    return records


def rank(records: list[dict[str, Any]], max_items: int) -> list[dict[str, Any]]:
    """Sort newest-first (no peer data available) and assign display ranks."""
    records.sort(key=lambda r: r["date"] or "", reverse=True)
    records = records[:max_items]
    for position, record in enumerate(records, start=1):
        record["rank"] = position
    return records


async def search_anime(
    query: str,
    sources: list[str] | None = None,
    max_items: int = 20,
) -> list[dict[str, Any]]:
    """Run every requested anime source concurrently and merge the results."""
    wanted = [normalize_source(s) for s in sources] if sources else list(ANIME_SOURCES)
    unknown = [s for s in wanted if s not in ANIME_SOURCES]
    if unknown:
        raise SystemExit(
            f"Unknown anime source(s): {', '.join(unknown)}. "
            f"Known: {', '.join(ANIME_SOURCES)}"
        )

    fetchers = []
    labels = []
    if "api.animes.garden" in wanted:
        fetchers.append(lambda c: search_animegarden(c, query, max_items))
        labels.append("api.animes.garden")
    if "anibt.net" in wanted:
        fetchers.append(lambda c: search_anibt(c, query))
        labels.append("anibt.net")

    async with httpx.AsyncClient(
        timeout=TIMEOUT, headers=HEADERS, follow_redirects=True
    ) as client:
        results = await asyncio.gather(
            *[fetcher(client) for fetcher in fetchers], return_exceptions=True
        )

    records: list[dict[str, Any]] = []
    for label, result in zip(labels, results):
        if isinstance(result, BaseException):
            print(f"warning: {label} failed: {result}", file=sys.stderr)
            continue
        records.extend(result)
    return rank(records, max_items)
