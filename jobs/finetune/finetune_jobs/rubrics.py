"""Load the versioned rubrics from the repository."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

# In the scorer container the rubrics are copied to /app/rubrics and RUBRIC_DIR points there.
RUBRIC_DIR = Path(os.environ.get("RUBRIC_DIR") or Path(__file__).resolve().parents[3] / "rubrics")
DIMENSIONS = ["demand", "competition", "differentiation", "feasibility", "risk", "learning"]


def load_rubric(dimension: str, directory: Path = RUBRIC_DIR) -> dict[str, Any]:
    data = yaml.safe_load((directory / f"{dimension}.yaml").read_text(encoding="utf-8"))
    if data["dimension"] != dimension:
        raise ValueError(f"{dimension}.yaml describes {data['dimension']}")
    return dict(data)


def rubric_text(rubric: dict[str, Any]) -> str:
    """The rubric as the plain text the scorer sees. Identical in training and at run time."""
    anchors = "\n".join(f"{k}: {v}" for k, v in sorted(rubric["anchors"].items()))
    rules = "\n".join(f"- {r}" for r in rubric["rules"])
    return (
        f"Dimension: {rubric['title']} (rubric {rubric['version']})\n"
        f"5 means: {rubric['five_means']}\n"
        f"Scale: {rubric['scale']}\n"
        f"Rules:\n{rules}\n"
        f"Anchors:\n{anchors}"
    )
