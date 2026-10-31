"""Parallel Web Systems search and extraction provider."""

import httpx

from scripts.config import get_env, is_disabled
from scripts.models import ExtractResponse, SearchResponse, SearchResultItem
from scripts.providers.base import BaseProvider


class ParallelProvider(BaseProvider):
    name = "parallel"
    supports_search = True
    supports_extract = True

    def is_available(self) -> bool:
        if is_disabled(self.name):
            return False
        return bool(get_env("PARALLEL_API_KEY"))

    def search(self, query: str, max_results: int = 10) -> SearchResponse:
        if not self.is_available():
            return SearchResponse(
                query=query,
                provider=self.name,
                error="PARALLEL_API_KEY not set or service disabled",
            )
        key = get_env("PARALLEL_API_KEY")
        try:
            resp = httpx.post(
                "https://api.parallel.ai/v1/search",
                headers={"Content-Type": "application/json", "x-api-key": key},
                json={"search_queries": [query], "mode": "advanced"},
                timeout=60.0,
            )
            resp.raise_for_status()
            results = resp.json().get("results", [])[:max_results]
            items: list[SearchResultItem] = []
            for item in results:
                excerpts = item.get("excerpts", None) or []
                excerpts_text = "\n".join(str(e) for e in excerpts)
                items.append(
                    SearchResultItem(
                        title=item.get("title", ""),
                        url=item.get("url", ""),
                        content=excerpts_text,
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
                error="PARALLEL_API_KEY not set or service disabled",
            )
        key = get_env("PARALLEL_API_KEY")
        try:
            resp = httpx.post(
                "https://api.parallel.ai/v1/extract",
                headers={"Content-Type": "application/json", "x-api-key": key},
                json={"urls": [url], "advanced_settings": {"full_content": True}},
                timeout=60.0,
            )
            resp.raise_for_status()
            data = resp.json()
            results = data.get("results", [])
            if results:
                item = results[0]
                excerpts = item.get("excerpts", None) or []
                body = item.get("full_content", "") or "\n".join(
                    str(e) for e in excerpts
                )
                return ExtractResponse(
                    url=item.get("url", url),
                    provider=self.name,
                    title=item.get("title", ""),
                    content=body,
                )
            errors = data.get("errors", [])
            if errors:
                err_type = errors[0].get("error_type", "unknown error")
                return ExtractResponse(url=url, provider=self.name, error=err_type)
            return ExtractResponse(
                url=url, provider=self.name, error="No content extracted"
            )
        except Exception as exc:
            return ExtractResponse(url=url, provider=self.name, error=str(exc))
