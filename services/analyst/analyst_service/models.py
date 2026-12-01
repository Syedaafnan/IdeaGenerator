"""Models of the analyst: configuration, niches, time series, gaps and the analysis result."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from idea_schemas import Evidence
from pydantic import BaseModel, Field

TrendLabel = Literal["rising", "flat", "saturated", "insufficient_data"]
CardKind = Literal["launch", "mention", "other"]


class AnalystConfig(BaseModel):
    """Versioned settings. The version is returned with every analysis so scores can cite it."""

    version: str
    seed: int = 7
    k: int = Field(default=40, ge=1)
    min_cluster_size: int = Field(default=15, ge=1)
    kmeans_iterations: int = Field(default=60, ge=1)
    name_terms: int = Field(default=3, ge=1, le=6)
    window_months: int = Field(default=24, ge=2)
    recent_months: int = Field(default=6, ge=1)
    min_window_cards: int = Field(default=12, ge=0)
    min_recent_cards: int = Field(default=5, ge=0)
    rising_growth: float = 0.3
    saturated_min_launches: int = Field(default=40, ge=0)
    saturated_launch_share: float = Field(default=0.5, ge=0, le=1)
    gap_min_demand: int = Field(default=10, ge=0)
    gap_evidence_items: int = Field(default=5, ge=1, le=20)
    gap_min_sources: int = Field(default=3, ge=1)
    gap_min_platforms: int = Field(default=2, ge=1)
    gap_max_source_share: float = Field(default=0.8, gt=0, le=1)
    rising_gap_bonus: float = Field(default=0.15, ge=0, le=1)
    complaint_cues: list[str] = Field(default_factory=list)
    launch_title_prefixes: list[str] = Field(default_factory=list)
    mention_title_prefixes: list[str] = Field(default_factory=list)
    launch_sources: list[str] = Field(default_factory=list)
    mention_sources: list[str] = Field(default_factory=list)


class MonthPoint(BaseModel):
    month: str  # YYYY-MM
    launches: int
    mentions: int
    total: int


class NicheFeatures(BaseModel):
    """Numbers for the scorers (M9). Names match the rubric feature lists."""

    n_sources: int
    n_platforms: int
    complaint_count: int
    trend_growth: float


class Niche(BaseModel):
    niche_id: str
    name: str
    terms: list[str]
    size: int
    launches: int
    mentions: int
    complaint_count: int
    source_mix: dict[str, int]
    source_purity: float
    recent_count: int
    prior_count: int
    trend_growth: float
    label: TrendLabel
    label_reason: str
    features: NicheFeatures
    example_card_ids: list[str]


class Gap(BaseModel):
    """A place with many unmet needs and few products, with the cards that show it."""

    gap_id: str
    niche_id: str
    niche_name: str
    summary: str
    demand: int
    launches: int
    complaint_count: int
    gap_score: float
    n_sources: int
    n_platforms: int
    meets_evidence_gate: bool
    trend_label: TrendLabel
    trend_growth: float
    evidence: list[Evidence]


class AnalysisMeta(BaseModel):
    analysis_version: str
    config_version: str
    computed_at: datetime
    as_of: datetime | None
    n_cards: int
    n_clustered: int
    n_niches: int
    n_dated_cards: int
    window_start: str | None
    window_end: str | None
    label_counts: dict[str, int]
    warnings: list[str]


class Analysis(BaseModel):
    meta: AnalysisMeta
    niches: list[Niche]
    series: dict[str, list[MonthPoint]]
    gaps: list[Gap]
    card_niche: dict[str, str]


class NicheMatch(BaseModel):
    niche_id: str
    name: str
    cards: int


class ForCardsRequest(BaseModel):
    card_ids: list[str] = Field(min_length=1, max_length=500)
