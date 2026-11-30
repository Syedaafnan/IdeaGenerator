"""Drift report: has the data or the score distribution moved since the baseline?

Population stability index (PSI) per dimension, for example source mix, niche mix or score
buckets. Rule of thumb: below 0.1 stable, 0.1 to 0.25 moderate, above 0.25 major.
"""

from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel

Level = Literal["stable", "moderate", "major"]
EPSILON = 1e-4
MODERATE = 0.1
MAJOR = 0.25


class DriftRequest(BaseModel):
    baseline: dict[str, dict[str, int]]
    current: dict[str, dict[str, int]]


class DimensionDrift(BaseModel):
    dimension: str
    psi: float
    level: Level
    biggest_shift: str | None
    baseline_total: int
    current_total: int


class DriftReport(BaseModel):
    overall: Level
    dimensions: list[DimensionDrift]
    missing_in_current: list[str]


def shares(counts: dict[str, int], categories: list[str]) -> list[float]:
    total = sum(counts.values())
    if total == 0:
        return [1.0 / len(categories)] * len(categories)
    return [max(counts.get(c, 0) / total, EPSILON) for c in categories]


def psi(baseline: dict[str, int], current: dict[str, int]) -> tuple[float, str | None]:
    categories = sorted(set(baseline) | set(current))
    if not categories:
        return 0.0, None
    b, c = shares(baseline, categories), shares(current, categories)
    parts = [(cur - base) * math.log(cur / base) for base, cur in zip(b, c, strict=True)]
    worst = max(range(len(categories)), key=lambda i: parts[i])
    return round(sum(parts), 4), categories[worst]


def level_of(value: float) -> Level:
    if value >= MAJOR:
        return "major"
    if value >= MODERATE:
        return "moderate"
    return "stable"


def drift_report(req: DriftRequest) -> DriftReport:
    dims: list[DimensionDrift] = []
    for name, base in req.baseline.items():
        if name not in req.current:
            continue
        value, worst = psi(base, req.current[name])
        dims.append(
            DimensionDrift(
                dimension=name,
                psi=value,
                level=level_of(value),
                biggest_shift=worst if value >= MODERATE else None,
                baseline_total=sum(base.values()),
                current_total=sum(req.current[name].values()),
            )
        )
    order: list[Level] = ["stable", "moderate", "major"]
    overall: Level = "stable"
    if dims:
        overall = max((d.level for d in dims), key=order.index)
    return DriftReport(
        overall=overall,
        dimensions=dims,
        missing_in_current=sorted(set(req.baseline) - set(req.current)),
    )
