# /// script
# requires-python = ">=3.14"
# dependencies = [
#     "cyclopts>=4.20.0",
#     "feedparser>=6.0.12",
#     "filelock>=3.0.0",
#     "loguru>=0.7.0",
#     "pydantic>=2.0.0",
#     "selectolax>=0.3.0",
#     "trafilatura>=2.0.0",
#     "whenever>=0.10.5",
# ]
# ///

import asyncio
import sys
import time
from pathlib import Path
from typing import Annotated

import rss_core as core
import trafilatura
from cyclopts import App, Parameter
from loguru import logger
from whenever import Instant

SKILL_DIR = Path(__file__).resolve().parent.parent
BLOG_SOURCE_PATH = SKILL_DIR / "blog-source.json"
OUTPUT_PATH = SKILL_DIR / "output" / "blog_output.json"
LOCK_PATH = SKILL_DIR / "output" / ".blog_fetch.lock"

BLOG_CATEGORY = "HN Popular Blogs"

# Default number of posts fetched as full text when --full is given without --limit.
FULL_TEXT_DEFAULT_LIMIT = 5


def _published_ts(published: str) -> float:
    """Parse a stored ISO timestamp into epoch seconds for sorting; 0.0 on failure."""
    try:
        return Instant.parse_iso(published).timestamp()
    except Exception:
        return 0.0


def _matches_keyword(article: dict, keyword: str) -> bool:
    needle = keyword.casefold()
    return (
        needle in (article.get("title") or "").casefold()
        or needle in (article.get("summary") or "").casefold()
    )


def extract_full_text(url: str) -> str | None:
    """Download an article page and extract its main text as Markdown.

    Retries the download once after a short delay: blogs often rate-limit
    requests that follow a feed crawl (the cache refresh above) with a fast
    error response, and the second attempt usually succeeds. Sites with
    strict bot protection (e.g. Cloudflare 403s) still fail — extraction is
    best-effort by design.

    Returns None when the page cannot be downloaded or no main text is found;
    failures are logged, never raised.
    """
    downloaded = None
    for attempt in range(2):
        try:
            downloaded = trafilatura.fetch_url(url)
        except Exception as exc:
            logger.warning(
                "Attempt {} download error for {}: {}", attempt + 1, url, exc
            )
        if downloaded:
            break
        if attempt == 0:
            time.sleep(2)
    if not downloaded:
        logger.warning("Failed to download article page: {}", url)
        return None
    try:
        text = trafilatura.extract(
            downloaded,
            output_format="markdown",
            include_comments=False,
        )
        if not text:
            logger.warning("No main text extracted from: {}", url)
            return None
        return text.strip()
    except Exception as exc:
        logger.warning("Failed to extract article text from {}: {}", url, exc)
        return None


def render_list(articles: list[dict], last_sync: str) -> str:
    """Render `[date] title (blog)` + summary blocks, newest first, with a total line."""
    blocks: list[str] = []
    for article in articles:
        summary = (article.get("summary") or "").strip()
        title = (article.get("title") or "").strip()
        published = core.format_published(article.get("published") or "")
        source = (article.get("source") or "").strip()
        stamp = f"[{published}]" if published else ""
        headline = f"{stamp} {title}".strip()
        if source:
            headline = f"{headline} ({source})".strip()
        blocks.append(f"{headline}\n{summary}" if summary else headline)
    if not blocks:
        return "no posts available"
    body = "\n\n".join(blocks)
    synced = core.format_published(last_sync)
    total_line = f"total {len(blocks)} posts"
    if synced:
        total_line += f" (synced {synced})"
    return f"{body}\n\n{total_line}"


def render_full(articles: list[dict], full_texts: dict[str, str | None]) -> str:
    """Render numbered Markdown sections with metadata + full text per article,
    so an AI agent can read the complete posts and summarize them.
    """
    sections: list[str] = []
    for idx, article in enumerate(articles, 1):
        lines = [
            f"## [{idx}] {(article.get('title') or '').strip()}",
            f"- blog: {(article.get('source') or '').strip()}",
            f"- date: {core.format_published(article.get('published') or '')}",
            f"- link: {article.get('link') or ''}",
        ]
        summary = (article.get("summary") or "").strip()
        if summary:
            lines.append(f"- summary: {summary}")
        text = full_texts.get(article.get("link") or "")
        body = text if text else "(full text unavailable)"
        lines.append(f"\n---\n\n{body}\n\n---")
        sections.append("\n".join(lines))
    return "\n\n".join(sections)


app = App(
    name="blog-fetch",
    help=(
        "Fetch the latest posts from HN's most popular 2025 blogs (blog-source.json), "
        "with keyword search and optional full-text extraction for AI summarization."
    ),
    help_flags=["--help", "-h"],
    version="1.5.0",
    default_parameter=Parameter(negative=(), show_default=False),
)


@app.default
async def main(
    *,
    keyword: Annotated[
        str | None,
        Parameter(
            name=["--keyword", "-k"],
            help=(
                "Case-insensitive keyword matched against post titles and summaries. "
                "Without it, the latest posts are shown."
            ),
        ),
    ] = None,
    full: Annotated[
        bool,
        Parameter(
            name=["--full"],
            help=(
                "Fetch each shown post's article page and output the extracted full "
                "text (Markdown) for AI reading. Defaults to "
                f"{FULL_TEXT_DEFAULT_LIMIT} posts unless --limit is set."
            ),
        ),
    ] = False,
    limit: Annotated[
        int,
        Parameter(
            help="Limit the number of posts shown. 0 means no limit.",
            show_default=True,
        ),
    ] = 0,
    refetch_interval_hours: Annotated[
        int,
        Parameter(
            help="Skip fetch if cache is newer than this many hours.", show_default=True
        ),
    ] = 4,
    within_hours: Annotated[
        int,
        Parameter(
            help=(
                "Only show posts published within this many hours. Use 0 to search "
                "all cached posts."
            ),
            show_default=True,
        ),
    ] = 24,
    debug: Annotated[
        bool,
        Parameter(
            name=["--debug"],
            help="Enable debug-level logging on stderr.",
        ),
    ] = False,
    fetch_only: Annotated[
        bool,
        Parameter(
            name=["--fetch-only"],
            help=(
                "Only refresh the cache; do not output any posts. "
                "Useful for warming the cache without producing output."
            ),
        ),
    ] = False,
):
    if debug:
        logger.remove()
        logger.add(sys.stderr, level="DEBUG")

    refetched = await core.fetch_all_news(
        BLOG_SOURCE_PATH, OUTPUT_PATH, LOCK_PATH, refetch_interval_hours
    )

    if fetch_only:
        if refetched:
            print("Fetch-only: blogs fetched successfully, cache refreshed.")
        else:
            print("Fetch-only: cache is fresh, no fetch needed.")
        return

    result = core.build_display(OUTPUT_PATH, {BLOG_CATEGORY}, within_hours)
    articles = [
        article
        for cat_articles in result["categories"].values()
        for article in cat_articles
    ]

    if keyword:
        articles = [a for a in articles if _matches_keyword(a, keyword)]

    # Newest first: feed order follows the source list, not publication time.
    articles.sort(key=lambda a: _published_ts(a.get("published") or ""), reverse=True)

    if full:
        effective_limit = limit if limit > 0 else FULL_TEXT_DEFAULT_LIMIT
        articles = articles[:effective_limit]
        tasks = [asyncio.to_thread(extract_full_text, a["link"]) for a in articles]
        texts = await asyncio.gather(*tasks)
        full_texts = dict(
            zip((a["link"] for a in articles), texts, strict=True), strict=True
        )
        print(render_full(articles, full_texts))
        return

    if limit > 0:
        articles = articles[:limit]
    print(render_list(articles, result["last_sync"]))


if __name__ == "__main__":
    app()
