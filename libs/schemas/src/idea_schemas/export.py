"""Write one JSON Schema file per contract into libs/schemas/json."""

from __future__ import annotations

import json
from pathlib import Path

from . import models

CONTRACTS: list[type[models.Base]] = [
    models.Profile,
    models.Card,
    models.Evidence,
    models.Idea,
    models.DimensionScore,
    models.GateFacts,
    models.Objection,
    models.VerdictRequest,
    models.VerdictResult,
    models.TraceRecord,
    models.VerdictConfig,
]


def main() -> None:
    out = Path(__file__).resolve().parents[2] / "json"
    out.mkdir(exist_ok=True)
    for model in CONTRACTS:
        path = out / f"{model.__name__}.schema.json"
        path.write_text(json.dumps(model.model_json_schema(), indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(CONTRACTS)} schemas to {out}")


if __name__ == "__main__":
    main()
