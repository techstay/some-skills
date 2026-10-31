"""Tavily search and extraction provider."""

from tavily import TavilyClient

from scripts.config import get_env, is_disabled
from scripts.models import ExtractResponse, SearchResponse, SearchResultItem
from scripts.providers.base import BaseProvider


class TavilyProvider(BaseProvider):
    name = "tavily"
    supports_search = True
    supports_extract = True

    def is_available(self) -> bool:
        if is_disabled(self.name):
            return False
        return bool(get_env("TAVILY_API_KEY"))

    def _get_client(self) -> TavilyClient | None:
        key = get_env("TAVILY_API_KEY")
        if not key:
            return None
        return TavilyClient(api_key=key)

    def search(self, query: str, max_results: int = 10) -> SearchResponse:
        if not self.is_available():
            return SearchResponse(
                query=query,
                provider=self.name,
                error="TAVILY_API_KEY not set or service disabled",
            )
        client = self._get_client()
        try:
            resp = client.search(
                query,
                max_results=max_results,
                include_answer="basic",
            )
            items: list[SearchResultItem] = []
            for item in resp.get("results", []):
                items.append(
                    SearchResultItem(
                        title=item.get("title", ""),
                        url=item.get("url", ""),
                        content=item.get("content", ""),
                    )
                )
            return SearchResponse(
                query=query,
                provider=self.name,
                results=items,
                answer=resp.get("answer"),
            )
        except Exception as exc:
            return SearchResponse(query=query, provider=self.name, error=str(exc))

    def extract(self, url: str) -> ExtractResponse:
        if not self.is_available():
            return ExtractResponse(
                url=url,
                provider=self.name,
                error="TAVILY_API_KEY not set or service disabled",
            )
        client = self._get_client()
        try:
            resp = client.extract(urls=[url], format="markdown")
            results = resp.get("results", [])
            if results:
                item = results[0]
                return ExtractResponse(
                    url=item.get("url", url),
                    provider=self.name,
                    content=item.get("raw_content", ""),
                )
            failed = resp.get("failed_results", [])
            if failed:
                err_msg = failed[0].get("error", "unknown error")
                return ExtractResponse(url=url, provider=self.name, error=err_msg)
            return ExtractResponse(
                url=url, provider=self.name, error="No content returned"
            )
        except Exception as exc:
            return ExtractResponse(url=url, provider=self.name, error=str(exc))
