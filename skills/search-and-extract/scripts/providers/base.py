"""Abstract base provider for search and extract."""

from abc import ABC, abstractmethod

from scripts.models import ExtractResponse, SearchResponse


class BaseProvider(ABC):
    """Abstract base class for all search and extraction providers."""

    name: str = ""
    supports_search: bool = True
    supports_extract: bool = True

    @abstractmethod
    def is_available(self) -> bool:
        """Check if the provider is enabled and required configuration/keys are present."""

    @abstractmethod
    def search(self, query: str, max_results: int = 10) -> SearchResponse:
        """Execute web search with query."""

    @abstractmethod
    def extract(self, url: str) -> ExtractResponse:
        """Extract content from URL."""
