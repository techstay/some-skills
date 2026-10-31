"""SearXNG local search provider."""

import httpx

from scripts import __version__
from scripts.config import get_env, is_disabled
from scripts.models import ExtractResponse, SearchResponse, SearchResultItem
from scripts.providers.base import BaseProvider

PROBE_TIMEOUT = 3.0


class SearxngProvider(BaseProvider):
    name = "searxng"
    supports_search = True
    supports_extract = False

    def _base_url(self) -> str:
        return get_env("SEARXNG_URL", "http://localhost:8888").rstrip("/")

    def is_available(self) -> bool:
        if is_disabled(self.name):
            return False
        try:
            resp = httpx.get(
                f"{self._base_url()}/search",
                params={"q": "ping", "format": "json"},
                headers={"User-Agent": f"search-extract/{__version__}"},
                timeout=PROBE_TIMEOUT,
            )
            return resp.status_code == 200
        except Exception:
            return False

    def search(self, query: str, max_results: int = 10) -> SearchResponse:
        if not self.is_available():
            return SearchResponse(
                query=query,
                provider=self.name,
                error="service disabled or SearXNG instance unreachable at "
                + self._base_url(),
            )
        try:
            resp = httpx.get(
                f"{self._base_url()}/search",
                params={"q": query, "format": "json"},
                headers={"User-Agent": f"search-extract/{__version__}"},
                timeout=60.0,
            )
            resp.raise_for_status()
            results = resp.json().get("results", [])[:max_results]
            items: list[SearchResultItem] = []
            for item in results:
                items.append(
                    SearchResultItem(
                        title=item.get("title", ""),
                        url=item.get("url", ""),
                        content=item.get("content", ""),
                    )
                )
            return SearchResponse(query=query, provider=self.name, results=items)
        except Exception as exc:
            return SearchResponse(query=query, provider=self.name, error=str(exc))

    def extract(self, url: str) -> ExtractResponse:
        return ExtractResponse(
            url=url, provider=self.name, error="SearXNG does not support extraction"
        )
