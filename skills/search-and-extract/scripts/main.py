"""Main entrypoint for search-and-extract CLI."""

import sys
from typing import Annotated

from cyclopts import App, Parameter
from loguru import logger

from scripts import __version__
from scripts.providers import resolve_extract_provider, resolve_search_provider

SEARCH_SERVICES = (
    "tavily",
    "exa",
    "ollama",
    "jina",
    "searxng",
    "parallel",
    "firecrawl",
)
EXTRACT_SERVICES = ("tavily", "exa", "ollama", "jina", "parallel", "firecrawl")

app = App(
    name="search-extract",
    help="Web search and content extraction across multiple providers.",
    help_flags=["--help", "-h"],
    version=__version__,
    default_parameter=Parameter(negative=(), show_default=False),
)


def _service_flags(
    services: tuple[str, ...], namespace: dict[str, object]
) -> dict[str, bool]:
    """Build the provider flag dict from the command's keyword arguments."""
    return {name: bool(namespace[name]) for name in services}


@app.command
def search(
    query: Annotated[str, Parameter(help="Search query")],
    tavily: Annotated[bool, Parameter(name="--tavily", help="Use Tavily")] = False,
    exa: Annotated[bool, Parameter(name="--exa", help="Use Exa")] = False,
    ollama: Annotated[
        bool, Parameter(name="--ollama", help="Use Ollama Cloud")
    ] = False,
    jina: Annotated[bool, Parameter(name="--jina", help="Use Jina AI")] = False,
    searxng: Annotated[
        bool, Parameter(name="--searxng", help="Use local SearXNG")
    ] = False,
    parallel: Annotated[
        bool, Parameter(name="--parallel", help="Use Parallel Web Systems")
    ] = False,
    firecrawl: Annotated[
        bool, Parameter(name="--firecrawl", help="Use Firecrawl")
    ] = False,
    max_results: Annotated[
        int, Parameter(name="--max-results", help="Max results (default 10)")
    ] = 10,
) -> None:
    """Search the web. Pick a backend with a --<service> flag; defaults to first available."""
    provider = resolve_search_provider(_service_flags(SEARCH_SERVICES, locals()))
    if not provider:
        sys.exit(1)

    response = provider.search(query=query, max_results=max_results)
    if response.error:
        logger.error("[{}] search failed: {}", response.provider, response.error)
        sys.exit(1)
    print(response.format_text())


@app.command
def extract(
    url: Annotated[str, Parameter(help="URL to extract")],
    tavily: Annotated[bool, Parameter(name="--tavily", help="Use Tavily")] = False,
    exa: Annotated[bool, Parameter(name="--exa", help="Use Exa")] = False,
    ollama: Annotated[
        bool, Parameter(name="--ollama", help="Use Ollama Cloud")
    ] = False,
    jina: Annotated[bool, Parameter(name="--jina", help="Use Jina AI")] = False,
    parallel: Annotated[
        bool, Parameter(name="--parallel", help="Use Parallel Web Systems")
    ] = False,
    firecrawl: Annotated[
        bool, Parameter(name="--firecrawl", help="Use Firecrawl")
    ] = False,
) -> None:
    """Extract content from a URL. Pick a backend with a --<service> flag; defaults to first available."""
    provider = resolve_extract_provider(_service_flags(EXTRACT_SERVICES, locals()))
    if not provider:
        sys.exit(1)

    response = provider.extract(url=url)
    if response.error:
        logger.error("[{}] extract failed: {}", response.provider, response.error)
        sys.exit(1)
    print(response.format_text())


def main():
    app()


if __name__ == "__main__":
    main()
