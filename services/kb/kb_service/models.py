"""API and internal models of the knowledge base."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from idea_schemas import Card, Evidence
from pydantic import BaseModel, Field

Mode = Literal["vector", "text", "hybrid"]


class Filters(BaseModel):
    sources: list[str] = Field(default_factory=list)
    platforms: list[str] = Field(default_factory=list)
    niches: list[str] = Field(default_factory=list)
    date_from: datetime | None = None
    date_to: datetime | None = None


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    k: int = Field(default=5, ge=1, le=50)
    mode: Mode = "hybrid"
    rerank: bool = True
    filters: Filters = Field(default_factory=Filters)
    # Relevance floor (see kb_service/config.py). On by default. A request may turn it off or use
    # its own limits, for example to measure retrieval without it.
    apply_floor: bool = True
    min_vector_score: float | None = None
    min_rerank_score: float | None = None


class Hit(BaseModel):
    """One retrieved card. `card_id` is the citation id; `evidence` is ready for scorers."""

    card_id: str
    title: str
    snippet: str
    url: str
    source: str
    platform: str
    niche: str | None
    published_at: datetime | None
    score: float
    vector_rank: int | None = None
    text_rank: int | None = None
    rerank_score: float | None = None
    vector_score: float | None = None
    evidence: Evidence


class SearchResponse(BaseModel):
    query: str
    mode: Mode
    reranked: bool
    count: int
    hits: list[Hit]
    # Candidates that were dropped because they were below the relevance floor, and the floor used
    # (None when no floor applied). count == 0 with dropped > 0 means "nothing relevant".
    dropped_below_floor: int = 0
    floor: dict[str, float] | None = None


class UpsertRequest(BaseModel):
    cards: list[Card] = Field(min_length=1, max_length=500)


class UpsertResponse(BaseModel):
    inserted: int
    updated: int
    total: int


class Coverage(BaseModel):
    total: int
    by_source: dict[str, int]
    by_platform: dict[str, int]
    by_niche: dict[str, int]
    oldest_published: datetime | None
    newest_published: datetime | None
    newest_fetched: datetime | None
    older_than_year_share: float
    hours_since_last_fetch: float | None
    stale: bool
