"""Computed features: numbers calculated in code from the evidence, never guessed by a model."""

from __future__ import annotations

from typing import Any

Evidence = dict[str, Any]
Idea = dict[str, Any]
Profile = dict[str, Any]


def available_hours(profile: Profile) -> float:
    return float(profile["weekly_hours"]) * float(profile["weeks_available"])


def evidence_features(evidence: list[Evidence]) -> dict[str, Any]:
    sources = {e["source"] for e in evidence}
    platforms = {e["platform"] for e in evidence}
    return {
        "evidence_count": len(evidence),
        "source_count": len(sources),
        "platform_count": len(platforms),
    }


def feature_block(
    dimension: str, idea: Idea, profile: Profile, evidence: list[Evidence]
) -> dict[str, Any]:
    feats = evidence_features(evidence)
    if dimension == "feasibility":
        hours = available_hours(profile)
        est = float(idea.get("estimated_hours") or 0)
        feats |= {
            "estimated_hours": est,
            "available_hours": hours,
            "hours_ratio": round(est / hours, 2) if hours else None,
        }
    elif dimension == "learning":
        wanted = {s.lower() for s in profile.get("wants_to_learn", [])}
        text = " ".join(
            [idea["title"], idea["description"], *idea.get("core_features", [])]
        ).lower()
        feats["wanted_skills_mentioned"] = sum(1 for s in wanted if s in text)
        feats["wanted_skills_total"] = len(wanted)
    elif dimension == "demand":
        feats["evidence_platforms"] = sorted(platforms_of(evidence))
    return feats


def platforms_of(evidence: list[Evidence]) -> set[str]:
    return {e["platform"] for e in evidence}
