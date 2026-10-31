# /// script
# requires-python = ">=3.14"
# dependencies = [
#     "cyclopts>=4.20.0",
#     "feedparser>=6.0.12",
#     "filelock>=3.0.0",
#     "loguru>=0.7.0",
#     "pydantic>=2.0.0",
#     "selectolax>=0.3.0",
#     "whenever>=0.10.5",
# ]
# ///

import enum
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated

import rss_core as core
from cyclopts import App, Parameter, Token
from loguru import logger

SKILL_DIR = Path(__file__).resolve().parent.parent
NEWS_SOURCE_PATH = SKILL_DIR / "news-source.json"
OUTPUT_PATH = SKILL_DIR / "output" / "rss_output.json"
LOCK_PATH = SKILL_DIR / "output" / ".rss_fetch.lock"


class Category(enum.Enum):
    """CLI-selectable news categories; values map to category names in news-source.json."""

    china = "China News"
    international = "International News"
    technology = "Technology"
    finance = "Business & Finance"
    politics = "Politics"
    sports = "Sports"
    science = "Science"
    health = "Health & Medicine"
    entertainment = "Entertainment"
    culture = "Culture & Education"


def _parse_categories(type_, tokens: Sequence[Token]) -> list[Category]:
    """Parse a comma-separated token like 'politics,technology' into a list of Categories."""
    result: list[Category] = []
    for part in tokens[0].value.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            result.append(Category[part])  # match by name (e.g. "politics")
        except KeyError:
            try:
                result.append(Category(part))  # match by value (e.g. "Politics")
            except ValueError:
                valid = ", ".join(c.name for c in Category)
                raise ValueError(
                    f"Invalid category '{part}'. Valid choices: {valid}"
                ) from None
    return result


app = App(
    name="rss-fetch",
    help="Fetch news from RSS feeds and output `[date] title` + summary blocks with a total count.",
    help_flags=["--help", "-h"],
    version="1.5.0",
    default_parameter=Parameter(negative=(), show_default=False),
)


@app.default
async def main(
    *,
    categories: Annotated[
        list[Category] | None,
        Parameter(
            name=["--category", "-c"],
            n_tokens=1,
            converter=_parse_categories,
            help=(
                "Categories to fetch. Comma-separated, e.g. -c politics,technology. "
                "Defaults to all categories."
            ),
        ),
    ] = None,
    refetch_interval_hours: Annotated[
        int,
        Parameter(
            help="Skip fetch if cache is newer than this many hours.", show_default=True
        ),
    ] = 4,
    within_hours: Annotated[
        int,
        Parameter(
            help="Only show news published within this many hours. Use 0 to show all.",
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
                "Only refresh the cache; do not output any news. "
                "Useful for warming the cache without producing output."
            ),
        ),
    ] = False,
):
    if debug:
        logger.remove()
        logger.add(sys.stderr, level="DEBUG")

    enabled_categories: set[str] = (
        {c.value for c in categories} if categories else {c.value for c in Category}
    )

    if not enabled_categories:
        logger.warning("No categories enabled, nothing to fetch.")
        return

    refetched = await core.fetch_all_news(
        NEWS_SOURCE_PATH, OUTPUT_PATH, LOCK_PATH, refetch_interval_hours
    )

    if fetch_only:
        if refetched:
            print("Fetch-only: news fetched successfully, cache refreshed.")
        else:
            print("Fetch-only: cache is fresh, no fetch needed.")
        return

    result = core.build_display(OUTPUT_PATH, enabled_categories, within_hours)
    print(core.render_news(result))


if __name__ == "__main__":
    app()
