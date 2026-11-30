"""Shared contracts for every module. Modules talk over HTTP using only these shapes."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

Score = Annotated[float, Field(ge=0.0, le=5.0)]
Unit = Annotated[float, Field(ge=0.0, le=1.0)]


class Base(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Dimension(StrEnum):
    DEMAND = "demand"
    COMPETITION = "competition"
    DIFFERENTIATION = "differentiation"
    FEASIBILITY = "feasibility"
    RISK = "risk"
    LEARNING = "learning"


# The first five dimensions are checked against the floor; learning is not.
FLOOR_DIMENSIONS = (
    Dimension.DEMAND,
    Dimension.COMPETITION,
    Dimension.DIFFERENTIATION,
    Dimension.FEASIBILITY,
    Dimension.RISK,
)


class Goal(StrEnum):
    STARTUP = "startup"
    PORTFOLIO = "portfolio"
    COURSE = "course"


class Verdict(StrEnum):
    GO = "GO"
    PIVOT = "PIVOT"
    NO_GO = "NO-GO"
    INSUFFICIENT = "INSUFFICIENT EVIDENCE"


class GateName(StrEnum):
    EVIDENCE = "evidence"
    FEASIBILITY = "feasibility"
    RISK = "risk"
    DUPLICATE = "duplicate"


class Profile(Base):
    profile_id: str
    version: int = Field(ge=1)
    goal: Goal
    weekly_hours: float = Field(gt=0)
    weeks_available: float = Field(gt=0)
    skills: list[str] = Field(default_factory=list)
    interests: list[str] = Field(default_factory=list)
    compute: str = "laptop"

    @property
    def available_hours(self) -> float:
        return self.weekly_hours * self.weeks_available


class Card(Base):
    """One idea card stored in the knowledge base."""

    card_id: str
    source: str
    platform: str
    url: str
    title: str
    text: str
    niche: str | None = None
    published_at: datetime | None = None
    fetched_at: datetime
    content_hash: str


class Evidence(Base):
    """A cited piece of a card. Every score and claim points at evidence ids."""

    evidence_id: str
    card_id: str
    source: str
    platform: str
    url: str
    snippet: str
    retrieved_at: datetime


class Idea(Base):
    idea_id: str
    title: str
    description: str
    target_user: str
    core_features: list[str] = Field(default_factory=list)
    estimated_hours: float | None = Field(default=None, ge=0)


class DimensionScore(Base):
    """Output of one scorer. No evidence ids means the scorer abstains."""

    dimension: Dimension
    score: Score | None = None
    confidence: Unit = 0.0
    evidence_ids: list[str] = Field(default_factory=list)
    abstained: bool = False
    rubric_version: str
    rationale: str = ""

    @model_validator(mode="after")
    def _evidence_or_abstain(self) -> DimensionScore:
        if self.abstained:
            if self.score is not None:
                raise ValueError("an abstaining scorer must not give a score")
            return self
        if self.score is None:
            raise ValueError("a score is required unless the scorer abstains")
        if not self.evidence_ids:
            raise ValueError("a score needs evidence ids, otherwise abstain")
        return self


class GateFacts(Base):
    """Facts the gates need. Computed in code by the validators, not by a model."""

    source_count: int = Field(ge=0)
    platform_count: int = Field(ge=0)
    estimated_hours: float = Field(ge=0)
    risk_blockers: list[str] = Field(default_factory=list)
    duplicate_product: str | None = None


class Objection(Base):
    """A Skeptic objection after the critic has checked it against evidence."""

    dimension: Dimension
    text: str
    accepted: bool
    evidence_ids: list[str] = Field(default_factory=list)


class VerdictRequest(Base):
    idea: Idea
    profile: Profile
    scores: list[DimensionScore]
    gate_facts: GateFacts
    objections: list[Objection] = Field(default_factory=list)
    config_version: str | None = None


class GateResult(Base):
    gate: GateName
    passed: bool
    detail: str = ""


class Flip(Base):
    """One sensitivity run that changed the verdict."""

    change: str
    verdict: Verdict


class WhatIf(Base):
    """Smallest single change that would change the verdict."""

    dimension: Dimension
    from_score: Score
    to_score: Score
    resulting_verdict: Verdict
    resulting_score: float


class VerdictResult(Base):
    verdict: Verdict
    score: float | None = None
    confidence: Unit
    gates: list[GateResult] = Field(default_factory=list)
    weakest_dimension: Dimension | None = None
    borderline: bool = False
    flips: list[Flip] = Field(default_factory=list)
    what_if: WhatIf | None = None
    explanation: str = ""
    evidence_ids: list[str] = Field(default_factory=list)
    profile_version: int
    rubric_version: str
    config_version: str


class TraceRecord(Base):
    """One step of one run, written to AgenticOps (M13)."""

    run_id: str
    step_id: str
    parent_step_id: str | None = None
    agent: str
    kind: str
    input_hash: str
    output_summary: str = ""
    evidence_ids: list[str] = Field(default_factory=list)
    prompt_version: str | None = None
    rubric_version: str | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    error: str | None = None
    started_at: datetime


class VerdictConfig(Base):
    """Rules kept in a ConfigMap and loaded by M11."""

    version: str
    t_go: float = 70.0
    t_no: float = 50.0
    floor: float = 1.5
    abstain_confidence: float = 0.5
    min_sources: int = 3
    min_platforms: int = 2
    duplicate_differentiation_pass: float = 3.0
    confidence_score_weight: float = 0.7
    confidence_source_weight: float = 0.3
    source_cap: int = 5
    objection_score_penalty: float = 0.5
    objection_max_penalty: float = 1.0
    objection_confidence_penalty: float = 0.1
    sensitivity_weight_delta: float = 0.2
    sensitivity_score_delta: float = 1.0
    weights: dict[Goal, dict[Dimension, float]] = Field(
        default_factory=lambda: {
            Goal.STARTUP: _w(25, 20, 20, 15, 15, 5),
            Goal.PORTFOLIO: _w(15, 15, 15, 25, 10, 20),
            Goal.COURSE: _w(10, 10, 15, 35, 10, 20),
        }
    )

    @model_validator(mode="after")
    def _weights_sum_to_100(self) -> VerdictConfig:
        for goal, w in self.weights.items():
            if set(w) != set(Dimension):
                raise ValueError(f"weights for {goal} must cover all six dimensions")
            if abs(sum(w.values()) - 100.0) > 1e-9:
                raise ValueError(f"weights for {goal} must add to 100")
        return self


def _w(d: float, c: float, f: float, fe: float, r: float, ln: float) -> dict[Dimension, float]:
    return {
        Dimension.DEMAND: d,
        Dimension.COMPETITION: c,
        Dimension.DIFFERENTIATION: f,
        Dimension.FEASIBILITY: fe,
        Dimension.RISK: r,
        Dimension.LEARNING: ln,
    }
