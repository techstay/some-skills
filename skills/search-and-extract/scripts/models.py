"""Data models for search-and-extract."""

from pydantic import BaseModel, Field


class SearchResultItem(BaseModel):
    """Single search result entry."""

    title: str = ""
    url: str = ""
    content: str = ""


class SearchResponse(BaseModel):
    """Aggregated search results from a provider."""

    query: str
    provider: str
    results: list[SearchResultItem] = Field(default_factory=list)
    answer: str | None = None
    error: str | None = None

    def format_text(self) -> str:
        """Format search response into standard LLM-friendly text blocks."""
        parts: list[str] = []
        if self.answer:
            parts.append(f"Answer: {self.answer}")
        for item in self.results:
            parts.append(f"## {item.title}\nURL: {item.url}\n{item.content}")
        return "\n---\n".join(parts) if parts else "No results found."


class ExtractResponse(BaseModel):
    """Extracted content from a URL."""

    url: str
    provider: str
    title: str = ""
    content: str = ""
    error: str | None = None

    def format_text(self) -> str:
        """Format extraction response into standard LLM-friendly text."""
        if self.error:
            return f"[{self.provider}] extract failed: {self.error}"
        if self.title:
            return f"## {self.url}\n{self.title}\n{self.content}"
        return f"## {self.url}\n{self.content}"
