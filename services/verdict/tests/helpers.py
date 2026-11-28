"""Builders shared by the tests."""

from __future__ import annotations

from collections.abc import Mapping

from idea_schemas import (
    Dimension,
    DimensionScore,
    GateFacts,
    Goal,
    Idea,
    Objection,
    Profile,
    VerdictConfig,
    VerdictRequest,
)

D = Dimension

# Worked example from the project description, section 5.4.
EXAMPLE_SCORES = {
    D.DEMAND: 3.5,
    D.COMPETITION: 2.0,
    D.DIFFERENTIATION: 3.0,
    D.FEASIBILITY: 4.0,
    D.RISK: 3.5,
    D.LEARNING: 4.5,
}


def cfg() -> VerdictConfig:
    return VerdictConfig(version="v1")


def dim_score(
    dim: Dimension, score: float | None, confidence: float = 0.8, abstained: bool = False
) -> DimensionScore:
    if abstained:
        return DimensionScore(
            dimension=dim, score=None, confidence=confidence, abstained=True, rubric_version="r1"
        )
    return DimensionScore(
        dimension=dim,
        score=score,
        confidence=confidence,
        evidence_ids=[f"ev-{dim.value}"],
        rubric_version="r1",
    )


def make_request(
    scores: Mapping[Dimension, float] | None = None,
    goal: Goal = Goal.PORTFOLIO,
    confidences: Mapping[Dimension, float] | None = None,
    abstain: tuple[Dimension, ...] = (),
    sources: int = 5,
    platforms: int = 2,
    est_hours: float = 40,
    weekly_hours: float = 10,
    weeks: float = 6,
    blockers: list[str] | None = None,
    duplicate: str | None = None,
    objections: list[Objection] | None = None,
    config_version: str | None = None,
) -> VerdictRequest:
    base = dict(EXAMPLE_SCORES if scores is None else scores)
    conf = dict(confidences or {})
    return VerdictRequest(
        idea=Idea(idea_id="i1", title="t", description="d", target_user="u"),
        profile=Profile(
            profile_id="p1", version=3, goal=goal, weekly_hours=weekly_hours, weeks_available=weeks
        ),
        scores=[dim_score(d, base[d], conf.get(d, 0.8), abstained=d in abstain) for d in Dimension],
        gate_facts=GateFacts(
            source_count=sources,
            platform_count=platforms,
            estimated_hours=est_hours,
            risk_blockers=blockers or [],
            duplicate_product=duplicate,
        ),
        objections=objections or [],
        config_version=config_version,
    )


def uniform(value: float) -> dict[Dimension, float]:
    return {d: value for d in Dimension}


def objection(dim: Dimension, accepted: bool = True) -> Objection:
    return Objection(dimension=dim, text="x", accepted=accepted, evidence_ids=["ev-obj"])
