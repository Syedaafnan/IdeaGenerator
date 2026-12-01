"""Models of the idea generator: settings, requests, the debate log and the response."""

from __future__ import annotations

from typing import Literal

from idea_schemas import Evidence, Idea, Objection, Profile
from pydantic import AliasChoices, BaseModel, Field


class IdeationConfig(BaseModel):
    """Limits and thresholds. The debate can never run longer than `max_rounds`."""

    version: str = "ideation-config@v1"
    max_rounds: int = Field(default=3, ge=1, le=3)
    max_gaps: int = Field(default=3, ge=1, le=10)
    ideas_per_gap: int = Field(default=3, ge=1, le=6)
    base_hours: float = Field(default=20.0, ge=0)
    hours_per_feature: float = Field(default=25.0, gt=0)
    max_features: int = Field(default=4, ge=1, le=8)
    defeat_competitors: int = Field(default=2, ge=1)
    competitor_overlap: float = Field(default=0.5, gt=0, le=1)
    search_k: int = Field(default=12, ge=1, le=50)
    min_keyword_len: int = Field(default=4, ge=2)


class DiscoverRequest(BaseModel):
    """`niche` and `count` are the names the orchestrator (M3) sends. The gateway can use
    `niche_hint` and `max_ideas`. Both spellings work."""

    profile: Profile
    niche_hint: str | None = Field(
        default=None, max_length=200, validation_alias=AliasChoices("niche_hint", "niche")
    )
    max_ideas: int = Field(
        default=5, ge=1, le=20, validation_alias=AliasChoices("max_ideas", "count")
    )
    rounds: int = Field(default=3, ge=1, le=3)


class Draft(BaseModel):
    """An idea while it is being debated. `keywords` is what competitors are compared against."""

    idea: Idea
    gap_id: str
    niche_name: str
    gap_score: float
    problem: str
    keywords: list[str]
    gap_evidence_ids: list[str]
    extra_evidence_ids: list[str] = Field(default_factory=list)
    focus_terms: list[str] = Field(default_factory=list)


class Competitor(BaseModel):
    evidence_id: str
    card_id: str
    title: str
    url: str
    overlap: float


class RoundLog(BaseModel):
    round: int
    competitors: int
    objections: list[Objection]
    action: Literal["kept", "revised", "dropped"]
    note: str


class ClaimCheck(BaseModel):
    """One claim of the idea checked by the critic (M12) against the evidence it cites."""

    claim_id: str
    text: str
    evidence_ids: list[str]
    status: str
    reason: str = ""


class RankedIdea(BaseModel):
    idea: Idea
    gap_id: str
    niche_name: str
    fit_score: float
    gap_evidence_ids: list[str]
    extra_evidence_ids: list[str]
    competitors: list[Competitor]
    objections: list[Objection]
    debate: list[RoundLog]
    evidence: list[Evidence]
    claim_checks: list[ClaimCheck] = Field(default_factory=list)
    reason: str


class DroppedIdea(BaseModel):
    idea: Idea
    gap_id: str
    round: int
    reason: str
    objection_evidence_ids: list[str]


class TraceStep(BaseModel):
    agent: str
    action: str
    detail: str


class DiscoverResponse(BaseModel):
    """`ideas` is the plain shared Idea list the orchestrator reads. `ranked` has the same
    ideas with their evidence, competitors, objections and debate, for the web UI."""

    ideas: list[Idea]
    ranked: list[RankedIdea]
    dropped: list[DroppedIdea]
    rounds_used: int
    gaps_considered: list[str]
    profile_version: int
    analysis_version: str | None
    config_version: str
    note: str | None = None
    # Guard summary: texts screened by M12 before use, those dropped as poisoned, and the claims
    # of the surviving ideas that M12 checked (and how many were removed as unsupported).
    evidence_screened: int = 0
    evidence_dropped: list[str] = Field(default_factory=list)
    claims_checked: int = 0
    claims_removed: int = 0
    trace: list[TraceStep]
