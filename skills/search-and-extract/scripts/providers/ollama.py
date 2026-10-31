"""Ollama Cloud search and extraction provider."""

import ollama

from scripts.config import get_env, is_disabled
from scripts.models import ExtractResponse, SearchResponse, SearchResultItem
from scripts.providers.base import BaseProvider


class OllamaProvider(BaseProvider):
    name = "ollama"
    supports_search = True
    supports_extract = True

    def is_available(self) -> bool:
        if is_disabled(self.name):
            return False
        return bool(get_env("OLLAMA_API_KEY"))

    def search(self, query: str, max_results: int = 10) -> SearchResponse:
        if not self.is_available():
            return SearchResponse(
                query=query,
                provider=self.name,
                error="OLLAMA_API_KEY not set or service disabled",
            )
        try:
            response = ollama.web_search(query, max_results=max_results)
            items: list[SearchResultItem] = []
            for item in getattr(response, "results", []):
                items.append(
                    SearchResultItem(
                        title=getattr(item, "title", "") or "",
                        url=getattr(item, "url", "") or "",
                        content=getattr(item, "content", "") or "",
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
                error="OLLAMA_API_KEY not set or service disabled",
            )
        try:
            response = ollama.web_fetch(url=url)
            return ExtractResponse(
                url=url,
                provider=self.name,
                title=getattr(response, "title", "") or "",
                content=getattr(response, "content", "") or "",
            )
        except Exception as exc:
            return ExtractResponse(url=url, provider=self.name, error=str(exc))
