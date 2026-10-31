"""Jina AI search and extraction provider."""

import httpx

from scripts.config import get_env, is_disabled
from scripts.models import ExtractResponse, SearchResponse, SearchResultItem
from scripts.providers.base import BaseProvider


class JinaProvider(BaseProvider):
    name = "jina"
    supports_search = True
    supports_extract = True

    def is_available(self) -> bool:
        return not is_disabled(self.name)

    def _headers(self) -> dict[str, str]:
        headers: dict[str, str] = {"Accept": "application/json"}
        key = get_env("JINA_API_KEY")
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return headers

    def search(self, query: str, max_results: int = 10) -> SearchResponse:
        if not self.is_available():
            return SearchResponse(
                query=query,
                provider=self.name,
                error="service disabled via DISABLE_JINA",
            )
        try:
            resp = httpx.post(
                "https://s.jina.ai/",
                json={"q": query, "num": max_results},
                headers=self._headers(),
                timeout=60.0,
            )
            resp.raise_for_status()
            data = resp.json().get("data", [])
            items: list[SearchResultItem] = []
            for item in data:
                items.append(
                    SearchResultItem(
                        title=item.get("title", ""),
                        url=item.get("url", ""),
                        content=item.get("content", "") or item.get("description", ""),
                    )
                )
            return SearchResponse(query=query, provider=self.name, results=items)
        except Exception as exc:
            return SearchResponse(query=query, provider=self.name, error=str(exc))

    def extract(self, url: str) -> ExtractResponse:
        if not self.is_available():
            return ExtractResponse(
                url=url, provider=self.name, error="service disabled via DISABLE_JINA"
            )
        try:
            resp = httpx.get(
                f"https://r.jina.ai/{url}",
                headers=self._headers(),
                timeout=60.0,
            )
            resp.raise_for_status()
            data = resp.json().get("data", {})
            return ExtractResponse(
                url=url,
                provider=self.name,
                title=data.get("title", ""),
                content=data.get("content", ""),
            )
        except Exception as exc:
            return ExtractResponse(url=url, provider=self.name, error=str(exc))
