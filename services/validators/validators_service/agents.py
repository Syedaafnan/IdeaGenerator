"""The four validation scorers. Each has its own search, its own rubric dimensions and failure path.

Demand and Pain, Competition and Differentiation, Feasibility and Learning for this student, Risk.
The four run in parallel. If one fails, only its dimensions abstain and the others still count.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from idea_schemas import (
    RUBRIC_VERSION,
    Dimension,
    DimensionScore,
    Evidence,
    GateFacts,
    Idea,
    Profile,
)
from pydantic import BaseModel, Field

from validators_service.clients import (
    KBClient,
    ScorerClient,
    TraceClient,
    parse_evidence,
)
from validators_service.facts import gate_facts, idea_text

PRODUCT_PLATFORMS = {"github"}  # platforms whose cards describe existing products
PRODUCT_TITLE_PREFIXES = ("show hn", "launch hn")  # Hacker News posts that announce a product


KNOWN_PLATFORMS = ("hn", "github", "stackexchange")


async def gather_hits(agent: Agent, idea: Idea, kb: KBClient) -> list[dict[str, Any]]:
    """Search the knowledge base for one agent.

    A title query can come back empty (the title is a product name), so it falls back to the
    demand query. The evidence gate needs two platforms, but an unfiltered search often returns
    Hacker News cards only, so the demand agent adds one filtered search per missing platform.
    """
    hits = await kb.search(agent.query(idea), min_rerank_score=agent.min_rerank_score)
    if not hits and agent.query is not demand_query:
        hits = await kb.search(demand_query(idea), min_rerank_score=DEMAND_FLOOR)
    if agent.fill_platforms and hits and len({h["platform"] for h in hits}) < 2:
        seen = {h["card_id"] for h in hits}
        for platform in KNOWN_PLATFORMS:
            if platform in {h["platform"] for h in hits}:
                continue
            more = await kb.search(
                agent.query(idea),
                k=4,
                min_rerank_score=agent.min_rerank_score,
                platforms=[platform],
            )
            hits += [h for h in more if h["card_id"] not in seen]
            seen |= {h["card_id"] for h in more}
    return hits


def is_product_card(platform: str, title: str) -> bool:
    return platform in PRODUCT_PLATFORMS or title.lower().startswith(PRODUCT_TITLE_PREFIXES)


# Measured by Arooj Abrar (`eval/relevance_calibration.py --shapes`, services/kb/README.md): cards
# are people describing problems, so the long description in the users' own words matches best
# for demand (floor -7: 0.78 of real ideas keep 3 cards against 0.14 of thin ones). Product
# names as titles score lower, so the title queries use the looser floor -9 (0.61 against 0.00).
DEMAND_FLOOR = -7.0
# The evidence gate counts only cards at or above this rerank score, so a thin idea cannot pass
# on weak cards that the looser title floor let in. Measured by Arooj Abrar on 13 ideas: -7 failed
# an idea with real evidence (v02), -8 closed the thin evidence leak (v25) and changed no other
# gate result. The scorers still receive the looser evidence.
GATE_FLOOR = -8.0
TITLE_FLOOR = -9.0


def demand_query(idea: Idea) -> str:
    return f"{idea.target_user} struggle with {idea.title}. {idea.description}"


def competition_query(idea: Idea) -> str:
    # Short and natural: the reranker drops almost everything for a long keyword-style query
    # (measured by Arooj Abrar, see services/kb/README.md).
    return idea.title


def fit_query(idea: Idea) -> str:
    return idea.title


def risk_query(idea: Idea) -> str:
    return idea.title


@dataclass(frozen=True)
class Agent:
    name: str
    dimensions: tuple[Dimension, ...]
    query: Callable[[Idea], str]
    min_rerank_score: float = TITLE_FLOOR
    fill_platforms: bool = False  # add one filtered search per platform not yet represented


AGENTS = [
    Agent("demand_pain", (Dimension.DEMAND,), demand_query, DEMAND_FLOOR, fill_platforms=True),
    Agent(
        "competition_differentiation",
        (Dimension.COMPETITION, Dimension.DIFFERENTIATION),
        competition_query,
    ),
    Agent("feasibility_learning", (Dimension.FEASIBILITY, Dimension.LEARNING), fit_query),
    Agent("risk", (Dimension.RISK,), risk_query),
]


class ValidateRequest(BaseModel):
    idea: Idea
    profile: Profile
    run_id: str | None = None


class AgentReport(BaseModel):
    agent: str
    dimensions: list[Dimension]
    evidence_count: int
    served_by: list[str]
    latency_ms: int
    cost_usd: float = 0.0
    error: str | None = None


class ValidationBundle(BaseModel):
    """Everything M11 needs: six scores, the gate facts and the evidence they cite."""

    run_id: str
    scores: list[DimensionScore] = Field(min_length=6, max_length=6)
    gate_facts: GateFacts
    evidence: list[Evidence]
    agents: list[AgentReport]


def abstain(dim: Dimension, reason: str) -> DimensionScore:
    return DimensionScore(
        dimension=dim, abstained=True, rubric_version=RUBRIC_VERSION, rationale=reason
    )


async def run_agent(
    agent: Agent,
    req: ValidateRequest,
    run_id: str,
    kb: KBClient,
    scorer: ScorerClient,
    traces: TraceClient,
) -> tuple[list[DimensionScore], list[dict[str, Any]], AgentReport]:
    started_at = datetime.now(UTC)
    started = time.monotonic()
    try:
        hits = await gather_hits(agent, req.idea, kb)
        evidence = parse_evidence(hits)
        bodies = [
            {
                "dimension": dim.value,
                "idea": req.idea.model_dump(mode="json"),
                "profile": req.profile.model_dump(mode="json"),
                "evidence": [e.model_dump(mode="json") for e in evidence],
            }
            for dim in agent.dimensions
        ]
        results = await asyncio.gather(*(scorer.score(b) for b in bodies))
        scores = [r[0] for r in results]
        served = [r[1] for r in results]
        cost = sum(r[2] for r in results)
        error = None
    except Exception as exc:
        cost = 0.0
        hits, evidence, served, error = [], [], [], f"{type(exc).__name__}: {exc}"
        scores = [abstain(d, f"{agent.name} could not run: {error}") for d in agent.dimensions]
    latency = int((time.monotonic() - started) * 1000)
    report = AgentReport(
        agent=agent.name,
        dimensions=list(agent.dimensions),
        evidence_count=len(evidence),
        served_by=served,
        latency_ms=latency,
        cost_usd=cost,
        error=error,
    )
    await traces.emit(
        run_id,
        f"{agent.name}-{uuid.uuid4().hex[:6]}",
        agent.name,
        "validation_agent",
        started_at,
        latency,
        ", ".join(f"{s.dimension.value}={'abstain' if s.abstained else s.score}" for s in scores),
        sorted({i for s in scores for i in s.evidence_ids}),
        error,
        {"idea_id": req.idea.idea_id, "query": agent.query(req.idea)},
        cost,
    )
    return scores, hits, report


def _with_known_evidence(score: DimensionScore, known: set[str]) -> DimensionScore:
    """R23: M11 cannot see the evidence list, so check here that every cited id exists."""
    if score.abstained or all(i in known for i in score.evidence_ids):
        return score
    kept = [i for i in score.evidence_ids if i in known]
    if not kept:
        return abstain(score.dimension, "cited evidence ids are not in the evidence bundle")
    return score.model_copy(update={"evidence_ids": kept})


async def validate(
    req: ValidateRequest, kb: KBClient, scorer: ScorerClient, traces: TraceClient
) -> ValidationBundle:
    run_id = req.run_id or f"run-{uuid.uuid4().hex[:10]}"
    outcomes = await asyncio.gather(
        *(run_agent(a, req, run_id, kb, scorer, traces) for a in AGENTS)
    )
    missing_hours = req.idea.estimated_hours is None
    by_dim: dict[Dimension, DimensionScore] = {}
    evidence: dict[str, Evidence] = {}
    gate_evidence: dict[str, Evidence] = {}
    candidates: list[tuple[str, str]] = []
    reports: list[AgentReport] = []
    for scores, hits, report in outcomes:
        reports.append(report)
        for s in scores:
            if missing_hours and s.dimension == Dimension.FEASIBILITY and not s.abstained:
                reason = "estimated_hours is missing, so feasibility cannot be judged"
                s = abstain(s.dimension, reason)
            by_dim[s.dimension] = s
        for h in hits:
            ev = Evidence.model_validate(h["evidence"])
            evidence[ev.evidence_id] = ev
            rerank = h.get("rerank_score")
            if rerank is None or rerank >= GATE_FLOOR:
                gate_evidence[ev.evidence_id] = ev
            if is_product_card(str(h.get("platform", "")), str(h.get("title", ""))):
                candidates.append((str(h.get("title", "")), str(h.get("snippet", ""))))
    ordered = [_with_known_evidence(by_dim[d], set(evidence)) for d in Dimension]
    return ValidationBundle(
        run_id=run_id,
        scores=ordered,
        gate_facts=gate_facts(req.idea, list(gate_evidence.values()), candidates),
        evidence=list(evidence.values()),
        agents=reports,
    )


__all__ = ["AGENTS", "ValidateRequest", "ValidationBundle", "idea_text", "validate"]
