"""API models of the Tool Layer."""

from __future__ import annotations

from typing import Literal

from idea_schemas import Card
from pydantic import BaseModel, Field


class Removal(BaseModel):
    """One thing the sanitiser took out or neutralised."""

    kind: str
    sample: str


class SanitiseResult(BaseModel):
    text: str
    removed: list[Removal] = Field(default_factory=list)
    injection_suspected: bool = False


class Envelope(BaseModel):
    """Fetched content is wrapped so downstream code and models treat it as data only."""

    untrusted: Literal[True] = True
    notice: str
    source: str
    url: str
    content: str
    delimited: str


class FetchRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2048)
    source: str | None = Field(default=None, max_length=64)


class FetchResponse(BaseModel):
    url: str
    source: str | None
    http_status: int
    content_type: str
    from_cache: bool
    empty: bool
    envelope: Envelope
    removed: list[Removal]
    injection_suspected: bool


class SourceInfo(BaseModel):
    name: str
    platform: str
    available: bool
    reason: str | None = None
    domains: list[str]


class SourcesResponse(BaseModel):
    sources: list[SourceInfo]


class SearchRequest(BaseModel):
    source: str = Field(min_length=1, max_length=64)
    query: str = Field(default="", max_length=200)
    limit: int = Field(default=10, ge=1, le=50)


class SearchResponse(BaseModel):
    source: str
    query: str
    status: Literal["ok", "empty", "skipped"]
    reason: str | None = None
    count: int
    cards: list[Card]
    removed: list[Removal] = Field(default_factory=list)
    injection_suspected: bool = False
