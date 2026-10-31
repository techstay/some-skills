"""Shared core for the rss-news skill's fetch scripts.

Extracted from rss-fetch.py so blog-fetch.py can reuse the same feed models,
conditional-fetch caching, and display helpers without duplicating logic.
Cache paths and source config paths are passed in by each entry point.
"""

import asyncio
import calendar
import json
import os
import socket
import sys
from pathlib import Path

import feedparser
from filelock import FileLock
from loguru import logger
from pydantic import BaseModel

try:
    # selectolax >= 1.0 removed the legacy "Modest" backend.
    from selectolax.lexbor import LexborHTMLParser as HTMLParser
except ImportError:  # older selectolax releases
    from selectolax.parser import HTMLParser
from whenever import Instant, ZonedDateTime

# Set a socket timeout so unreachable/hanging feeds don't block the whole fetch forever.
# Applied at request time (feedparser reads the default timeout per connection), so it
# only needs to be set before fetching, not before importing.
socket.setdefaulttimeout(20)

# Default to INFO so debug logs stay quiet unless --debug is passed.
logger.remove()
logger.add(sys.stderr, level="INFO")

# All timestamps are stored and displayed in this timezone.
TIMEZONE = "Asia/Shanghai"

# Set a custom user agent to avoid being blocked by some RSS feeds.
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36"
feedparser.USER_AGENT = USER_AGENT


class NewsItem(BaseModel):
    title: str
    link: str
    summary: str
    published: str


class FeedSource(BaseModel):
    display_name: str
    name: str
    url: str
    etag: str | None = None
    modified: str | None = None
    news: list[NewsItem] | None = None


class FeedCategory(BaseModel):
    category: str
    sources: list[FeedSource]


class FeedConfig(BaseModel):
    categories: list[FeedCategory]

    @classmethod
    def load(cls, path: Path) -> "FeedConfig":
        raw = json.loads(path.read_text(encoding="utf-8"))
        return cls.model_validate(raw)


class FeedOutput(BaseModel):
    last_sync: str
    article_count: int
    categories: dict[str, FeedCategory]


def write_output(output: FeedOutput, output_path: Path) -> None:
    """Write the cache atomically so concurrent readers never see a partial file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = output_path.with_name(f".{output_path.stem}.{os.getpid()}.tmp")
    tmp.write_text(
        json.dumps(output.model_dump(), indent=2, ensure_ascii=False), encoding="utf-8"
    )
    os.replace(tmp, output_path)


def fetch_news(source: FeedSource) -> None:
    """Fetch news from a given RSS feed source and update it with the latest news items."""
    try:
        d = feedparser.parse(
            source.url,
            etag=source.etag,
            modified=source.modified,
        )

        if getattr(d, "status", None) == 304:
            logger.debug("No new news for source: {}", source.name)
            return

        if d.bozo:
            logger.warning(
                "Feed parse warning for {}: {}", source.name, d.bozo_exception
            )

        if not d.entries:
            # Keep previously cached items: some feeds answer rate limits or
            # misconfiguration with a valid but empty document, and wiping the
            # cache here would erase history still inside the display window.
            logger.debug("Empty feed for {}, keeping cached items.", source.name)
            return

        news_items = []
        for entry in d.entries:
            title = entry.get("title", "No Title")
            link = entry.get("link", "")
            summary = entry.get("summary", "")

            # Parse published time into an ISO-8601 string; fall back to now if unparseable.
            published_parsed = entry.get("published_parsed") or entry.get(
                "updated_parsed"
            )
            if published_parsed:
                # time.struct_time -> UTC timestamp -> ZonedDateTime -> ISO string
                try:
                    ts = calendar.timegm(published_parsed)
                    published_iso = (
                        Instant.from_timestamp(ts).to_tz(TIMEZONE).format_iso()
                    )
                except Exception as exc:
                    logger.warning(
                        "Failed to parse published time for {!r}: {}", title, exc
                    )
                    published_iso = ZonedDateTime.now(TIMEZONE).format_iso()
            else:
                published_iso = ZonedDateTime.now(TIMEZONE).format_iso()

            # Clean HTML tags and excessive whitespace from summary
            if summary:
                tree = HTMLParser(summary)
                # Strip out style and script tags entirely before extracting text
                for node in tree.css("style, script"):
                    node.decompose()
                text = tree.text(separator=" ")
                # Collapse all runs of whitespace (spaces, tabs, newlines) into a single space
                summary = " ".join(text.split()).strip()

            news_items.append(
                NewsItem(
                    title=title,
                    link=link,
                    summary=summary,
                    published=published_iso,
                )
            )

        source.news = news_items
        source.etag = d.get("etag")
        source.modified = d.get("modified")
    except Exception as exc:
        logger.error("Error fetching feed {}: {}", source.name, exc)


def load_config(config_path: Path, output_path: Path) -> FeedConfig:
    feed_config = FeedConfig.load(config_path)

    # Pre-populate etag/modified from previous output so conditional GETs work across runs.
    # Match by URL, not name: source configs deliberately reuse display names across feeds
    # (e.g. two "CNBC" feeds), and name-based matching would cross-wire their caches.
    if output_path.exists():
        try:
            cached_output = FeedOutput.model_validate_json(
                output_path.read_text(encoding="utf-8")
            )
            for category in feed_config.categories:
                cached_category = cached_output.categories.get(category.category)
                if cached_category:
                    for source in category.sources:
                        cached_source = next(
                            (s for s in cached_category.sources if s.url == source.url),
                            None,
                        )
                        if cached_source:
                            source.etag = cached_source.etag
                            source.modified = cached_source.modified
                            source.news = cached_source.news
        except Exception as exc:
            logger.warning("Failed to restore previous cache headers: {}", exc)

    return feed_config


def should_refetch(output_path: Path, refetch_interval_hours: int) -> bool:
    """Return True if the cache is missing, invalid, or older than the refetch interval."""
    if not output_path.exists():
        return True
    try:
        cached = FeedOutput.model_validate_json(output_path.read_text(encoding="utf-8"))
        elapsed = Instant.now() - Instant.parse_iso(cached.last_sync)
        if elapsed.total("hours") < refetch_interval_hours:
            logger.debug(
                "Cache is fresh ({}h < {}h), skipping fetch.",
                elapsed.total("hours"),
                refetch_interval_hours,
            )
            return False
        return True
    except Exception as exc:
        logger.warning("Cache corrupted or unreadable ({}), forcing refetch.", exc)
        return True


async def fetch_all_news(
    config_path: Path,
    output_path: Path,
    lock_path: Path,
    refetch_interval_hours: int,
) -> bool:
    """Refresh the cache if stale, guarded by a cross-process file lock.

    Returns True if the cache was refreshed, False if it was already fresh.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Double-checked locking pattern: fast check outside lock
    if not should_refetch(output_path, refetch_interval_hours):
        logger.debug("Cache is fresh (checked outside lock), skipping fetch.")
        return False

    with FileLock(lock_path):
        # Re-check freshness once inside the lock
        if not should_refetch(output_path, refetch_interval_hours):
            logger.debug("Cache is fresh (updated by another process), skipping fetch.")
            return False

        feed_config = load_config(config_path, output_path)

        all_sources: list[FeedSource] = []
        for category in feed_config.categories:
            all_sources.extend(category.sources)

        tasks = [asyncio.to_thread(fetch_news, source) for source in all_sources]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        for source, result in zip(all_sources, results):
            if isinstance(result, Exception):
                logger.error(
                    "Failed to fetch news for source: {}\n{}", source.name, result
                )

        output = FeedOutput(
            last_sync=ZonedDateTime.now(TIMEZONE).format_iso(),
            article_count=sum(
                len(source.news) for source in all_sources if source.news
            ),
            categories={
                category.category: category for category in feed_config.categories
            },
        )
        write_output(output, output_path)
        logger.debug("Saved output cache to {}", output_path)
        return True


def build_display(
    output_path: Path, enabled_categories: set[str], within_hours: int
) -> dict:
    """Read the output cache and build the display payload, filtered by category and time."""
    if not output_path.exists():
        logger.warning("Output file {} not found.", output_path)
        return {"last_sync": "", "article_count": 0, "categories": {}}

    try:
        output = FeedOutput.model_validate_json(output_path.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.error("Failed to parse output cache: {}", exc)
        return {"last_sync": "", "article_count": 0, "categories": {}}

    now = Instant.now()
    display: dict[str, list[dict[str, str]]] = {}
    total_articles = 0
    # Articles are deduplicated by normalized title across ALL enabled categories:
    # wire services syndicate the same story to many feeds, and without this the
    # same headline shows up once per source.
    seen_titles: set[str] = set()
    for cat_name, cat in output.categories.items():
        if cat_name not in enabled_categories:
            continue
        articles: list[dict[str, str]] = []
        for source in cat.sources:
            if not source.news:
                continue
            for item in source.news:
                # Skip empty/whitespace-only summaries here (not at render time) so
                # article_count always matches the number of rendered blocks.
                if not (item.summary or "").strip():
                    continue
                if within_hours > 0:
                    try:
                        item_instant = Instant.parse_iso(item.published)
                        if (now - item_instant).total("hours") > within_hours:
                            continue
                    except Exception:
                        # Unparseable timestamps are kept; feeds normally ship
                        # parseable dates, and fetch time is stored as fallback.
                        logger.debug(
                            "Failed to parse published time, keeping item: {}",
                            item.published,
                        )
                title_key = " ".join((item.title or "").split()).casefold()
                if title_key and title_key in seen_titles:
                    logger.debug("Duplicate title skipped: {}", item.title)
                    continue
                if title_key:
                    seen_titles.add(title_key)
                articles.append(
                    {
                        "title": item.title,
                        "link": item.link,
                        "summary": item.summary,
                        "published": item.published,
                        "source": source.display_name,
                    }
                )
        display[cat_name] = articles
        total_articles += len(articles)

    return {
        "last_sync": output.last_sync,
        "article_count": total_articles,
        "categories": display,
    }


def format_published(published: str) -> str:
    """Render a stored ISO timestamp as `YYYY-MM-DD HH:MM` in Asia/Shanghai.

    whenever's ZonedDateTime has no strftime/format_common_iso, so the local ISO
    string is truncated after slicing off seconds/offset and its "T" separator is
    swapped for a space. Falls back to the raw prefix when parsing fails, so a
    missing or garbled timestamp never breaks rendering.
    """
    try:
        local = Instant.parse_iso(published).to_tz(TIMEZONE).format_iso()
        return f"{local[:10]} {local[11:16]}"
    except Exception:
        return published[:16].replace("T", " ", 1)


def render_news(display: dict) -> str:
    """Render each article as a `[YYYY-MM-DD HH:MM] title` line followed by its
    summary on the next line, blocks separated by a blank line, followed by a
    trailing `total n news (synced YYYY-MM-DD HH:MM)` line reporting the block
    count and the cache's last sync time.
    """
    blocks: list[str] = []
    for articles in display["categories"].values():
        for article in articles:
            summary = (article.get("summary") or "").strip()
            if not summary:
                continue
            title = (article.get("title") or "").strip()
            published = format_published(article.get("published") or "")
            stamp = f"[{published}]" if published else ""
            headline = f"{stamp} {title}".strip() if title else stamp
            blocks.append(f"{headline}\n{summary}" if headline else summary)
    body = "\n\n".join(blocks)
    if not blocks:
        return "no news available"
    synced = format_published(display.get("last_sync") or "")
    total_line = f"total {len(blocks)} news"
    if synced:
        total_line += f" (synced {synced})"
    return f"{body}\n\n{total_line}"
