"""Provider registry and resolution logic."""

from loguru import logger

from scripts.providers.base import BaseProvider
from scripts.providers.exa import ExaProvider
from scripts.providers.firecrawl import FirecrawlProvider
from scripts.providers.jina import JinaProvider
from scripts.providers.ollama import OllamaProvider
from scripts.providers.parallel import ParallelProvider
from scripts.providers.searxng import SearxngProvider
from scripts.providers.tavily import TavilyProvider

PROVIDERS: dict[str, BaseProvider] = {
    "tavily": TavilyProvider(),
    "exa": ExaProvider(),
    "ollama": OllamaProvider(),
    "jina": JinaProvider(),
    "searxng": SearxngProvider(),
    "parallel": ParallelProvider(),
    "firecrawl": FirecrawlProvider(),
}

SEARCH_ORDER: list[str] = [
    "tavily",
    "exa",
    "ollama",
    "jina",
    "searxng",
    "parallel",
    "firecrawl",
]

EXTRACT_ORDER: list[str] = [
    "tavily",
    "exa",
    "ollama",
    "jina",
    "parallel",
    "firecrawl",
]


def _resolve_explicit(name: str, capability: str) -> BaseProvider | None:
    """Resolve an explicitly requested provider, enforcing capability and availability."""
    provider = PROVIDERS.get(name)
    if not provider:
        logger.error("Unknown provider: {}", name)
        return None
    if not getattr(provider, capability):
        logger.error("Service '{}' does not support this operation", name)
        return None
    if not provider.is_available():
        logger.error(
            "Service '{}' is not available (missing API key, disabled via "
            "DISABLE_{}, or unreachable)",
            name,
            name.upper(),
        )
        return None
    return provider


def resolve_search_provider(flags: dict[str, bool]) -> BaseProvider | None:
    """Resolve which search provider to use based on CLI flags and availability."""
    chosen = [name for name, is_set in flags.items() if is_set]
    if len(chosen) > 1:
        logger.error(
            "Multiple services selected: {}; specify only one --<service> flag",
            ", ".join(chosen),
        )
        return None

    if chosen:
        return _resolve_explicit(chosen[0], "supports_search")

    # Default fallback: pick first available
    for name in SEARCH_ORDER:
        provider = PROVIDERS[name]
        if provider.supports_search and provider.is_available():
            logger.info("No service specified; using first available: {}", name)
            return provider

    logger.error(
        "No available search service. Set an API key (e.g. TAVILY_API_KEY) or enable a service."
    )
    return None


def resolve_extract_provider(flags: dict[str, bool]) -> BaseProvider | None:
    """Resolve which extraction provider to use based on CLI flags and availability."""
    chosen = [name for name, is_set in flags.items() if is_set]
    if len(chosen) > 1:
        logger.error(
            "Multiple services selected: {}; specify only one --<service> flag",
            ", ".join(chosen),
        )
        return None

    if chosen:
        return _resolve_explicit(chosen[0], "supports_extract")

    # Default fallback: pick first available
    for name in EXTRACT_ORDER:
        provider = PROVIDERS[name]
        if provider.supports_extract and provider.is_available():
            logger.info("No service specified; using first available: {}", name)
            return provider

    logger.error(
        "No available extract service. Set an API key (e.g. TAVILY_API_KEY) or enable a service."
    )
    return None
