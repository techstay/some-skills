"""Firecrawl search and extraction provider."""

from firecrawl import Firecrawl

from scripts.config import get_env, is_disabled
from scripts.models import ExtractResponse, SearchResponse, SearchResultItem
from scripts.providers.base import BaseProvider


class FirecrawlProvider(BaseProvider):
    name = "firecrawl"
    supports_search = True
    supports_extract = True

    def is_available(self) -> bool:
        return not is_disabled(self.name)

    def _get_client(self) -> Firecrawl:
        key = get_env("FIRECRAWL_API_KEY")
        return Firecrawl(api_key=key) if key else Firecrawl()

    def search(self, query: str, max_results: int = 10) -> SearchResponse:
        if not self.is_available():
            return SearchResponse(
                query=query,
                provider=self.name,
                error="service disabled via DISABLE_FIRECRAWL",
            )
        try:
            app = self._get_client()
            result = app.search(query, limit=max_results)
            items: list[SearchResultItem] = []
            for item in getattr(result, "web", None) or []:
                items.append(
                    SearchResultItem(
                        title=getattr(item, "title", "") or "",
                        url=getattr(item, "url", "") or "",
                        content=getattr(item, "description", "") or "",
                    )
                )
            return SearchResponse(query=query, provider=self.name, results=items)
        except Exception as exc:
            return SearchResponse(query=query, provider=self.name, error=str(exc))

    def extract(self, url: str) -> ExtractResponse:
        if not self.is_available():
            return ExtractResponse(
                url=url,
                provider=self.name,
                error="service disabled via DISABLE_FIRECRAWL",
            )
        try:
            app = self._get_client()
            doc = app.scrape(url, formats=["markdown"])
            metadata = getattr(doc, "metadata", None)
            title = getattr(metadata, "title", "") if metadata else ""
            content = getattr(doc, "markdown", "") or ""
            return ExtractResponse(
                url=url, provider=self.name, title=title, content=content
            )
        except Exception as exc:
            return ExtractResponse(url=url, provider=self.name, error=str(exc))
