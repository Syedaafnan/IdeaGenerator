"""Turn a request into a validated DimensionScore. Evidence or abstain, always."""

from __future__ import annotations

import os
import time
from typing import Any, Literal

from finetune_jobs.prompts import LabelError, chat_messages, user_prompt, validate_label
from idea_schemas import RUBRIC_VERSION, Dimension, DimensionScore, Evidence, Idea, Profile
from pydantic import BaseModel, Field

from scorer_service.backends import Backend, BackendError, parse_json_object

EVIDENCE_LIMIT = 8
SNIPPET_CHARS = 280


class ScoreRequest(BaseModel):
    dimension: Dimension
    idea: Idea
    profile: Profile
    evidence: list[Evidence] = Field(max_length=50)


class ScoreResponse(BaseModel):
    score: DimensionScore
    served_by: Literal["local", "hosted", "none"]
    attempts: int
    latency_ms: int
    cost_usd: float = 0.0


def call_cost(served: str) -> float:
    """Shadow price of one scoring call. The local model costs nothing. The hosted free tier
    is billed at a configurable price so budgets and the dashboard show a real spend."""
    if served != "hosted":
        return 0.0
    return float(os.environ.get("HOSTED_COST_PER_CALL_USD", "0.0005"))


def to_prompt_dicts(
    req: ScoreRequest,
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """The same dictionaries the training data was built from, with short evidence references."""
    idea = {
        "idea_id": req.idea.idea_id,
        "title": req.idea.title,
        "description": req.idea.description,
        "target_user": req.idea.target_user,
        "core_features": req.idea.core_features,
        "estimated_hours": req.idea.estimated_hours,
    }
    profile = {
        "profile_id": req.profile.profile_id,
        "goal": req.profile.goal.value,
        "weekly_hours": req.profile.weekly_hours,
        "weeks_available": req.profile.weeks_available,
        "skills": req.profile.skills,
        "wants_to_learn": req.profile.interests,
        "compute": req.profile.compute,
    }
    evidence = [
        {
            "ref": f"E{n}",
            "evidence_id": e.evidence_id,
            "source": e.source,
            "platform": e.platform,
            "snippet": e.snippet[:SNIPPET_CHARS],
        }
        for n, e in enumerate(req.evidence[:EVIDENCE_LIMIT], start=1)
    ]
    return idea, profile, evidence


def abstain(dimension: Dimension, reason: str) -> DimensionScore:
    return DimensionScore(
        dimension=dimension, abstained=True, rubric_version=RUBRIC_VERSION, rationale=reason
    )


def try_backend(
    backend: Backend, messages: list[dict[str, str]], refs: set[str]
) -> dict[str, Any] | None:
    """One attempt. Returns a validated label or None when the reply breaks the rules."""
    try:
        label: dict[str, Any] = validate_label(parse_json_object(backend.complete(messages)), refs)
        return label
    except (BackendError, LabelError):
        return None


def score(
    req: ScoreRequest,
    local: Backend,
    hosted: Backend | None = None,
    retries: int = 1,
) -> ScoreResponse:
    started = time.monotonic()
    if not req.evidence:
        return ScoreResponse(
            score=abstain(req.dimension, "No evidence was found, so the scorer abstains."),
            served_by="none",
            attempts=0,
            latency_ms=0,
        )
    idea, profile, evidence = to_prompt_dicts(req)
    refs = {e["ref"] for e in evidence}
    by_ref = {e["ref"]: e["evidence_id"] for e in evidence}
    messages = chat_messages(user_prompt(req.dimension.value, idea, profile, evidence))

    label = None
    served: Literal["local", "hosted", "none"] = "none"
    attempts = 0
    # R21: one overall deadline, so the caller (180 s) never gives up while the scorer still works
    deadline = started + float(os.environ.get("SCORE_DEADLINE_S", "150"))
    for _ in range(retries + 1):
        if attempts and time.monotonic() > deadline:
            break
        attempts += 1
        label = try_backend(local, messages, refs)
        if label is not None:
            served = "local"
            break
    if label is None and hosted is not None and time.monotonic() < deadline:
        attempts += 1
        label = try_backend(hosted, messages, refs)
        served = "hosted" if label is not None else "none"

    latency = int((time.monotonic() - started) * 1000)
    if label is None:
        reason = "The model gave no valid answer, so the scorer abstains."
        return ScoreResponse(
            score=abstain(req.dimension, reason),
            served_by="none",
            attempts=attempts,
            latency_ms=latency,
        )
    if label.get("abstain"):
        return ScoreResponse(
            score=abstain(req.dimension, label.get("rationale") or "The model abstained."),
            served_by=served,
            attempts=attempts,
            latency_ms=latency,
        )
    return ScoreResponse(
        score=DimensionScore(
            dimension=req.dimension,
            score=label["score"],
            confidence=label["confidence"],
            evidence_ids=[by_ref[r] for r in label["evidence_ids"]],  # refs back to real ids
            rubric_version=RUBRIC_VERSION,
            rationale=label["rationale"],
        ),
        served_by=served,
        attempts=attempts,
        latency_ms=latency,
        cost_usd=call_cost(served),
    )
