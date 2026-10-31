"""Data models for ActivityWatch category configuration."""

from pydantic import BaseModel, ConfigDict


class CategoryRule(BaseModel):
    """A single classification rule matched against window app/title."""

    model_config = ConfigDict(extra="allow")

    type: str  # "regex" or "none"
    regex: str | None = None
    ignore_case: bool | None = None


class Category(BaseModel):
    """An ActivityWatch category entry from the 'classes' server setting."""

    model_config = ConfigDict(extra="allow")

    name: list[str]
    rule: CategoryRule
    id: int | None = None
    data: dict | None = None
