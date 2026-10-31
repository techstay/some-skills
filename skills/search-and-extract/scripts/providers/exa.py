"""Exa search and extraction provider."""

from exa_py import Exa

from scripts.config import get_env, is_disabled
from scripts.models import ExtractResponse, SearchResponse, SearchResultItem
from scripts.providers.base import BaseProvider


class ExaProvider(BaseProvider):
    name = "exa"
    supports_search = True
    supports_extract = True

    def is_available(self) -> bool:
        if is_disabled(self.name):
            return False
        return bool(get_env("EXA_API_KEY"))

    def _get_client(self) -> Exa | None:
        key = get_env("EXA_API_KEY")
        if not key:
            return None
        return Exa(api_key=key)

    def search(self, query: str, max_results: int = 10) -> SearchResponse:
        if not self.is_available():
            return SearchResponse(
                query=query,
                provider=self.name,
                error="EXA_API_KEY not set or service disabled",
            )
        client = self._get_client()
        try:
            result = client.search(
                query,
                num_results=max_results,
                type="auto",
                contents={"highlights": True},
            )
            items: list[SearchResultItem] = []
            for item in getattr(result, "results", []):
                highlights = getattr(item, "highlights", None) or []
                items.append(
                    SearchResultItem(
                        title=getattr(item, "title", "") or "",
                        url=getattr(item, "url", "") or "",
                        content="\n".join(str(h) for h in highlights),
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
                error="EXA_API_KEY not set or service disabled",
            )
        client = self._get_client()
        try:
            result = client.get_contents(url, text=True)
            results = getattr(result, "results", [])
            if not results:
                return ExtractResponse(
                    url=url, provider=self.name, error=f"No content found for {url}"
                )
            item = results[0]
            return ExtractResponse(
                url=url,
                provider=self.name,
                title=getattr(item, "title", "") or "",
                content=getattr(item, "text", "") or "",
            )
        except Exception as exc:
            return ExtractResponse(url=url, provider=self.name, error=str(exc))
