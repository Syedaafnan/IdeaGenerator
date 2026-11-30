"""Turn the hand-checked CSV into data/checked.jsonl.

Fill the column your_score in data/to_check.csv for at least 60 rows (a number from 0 to 5 in
half points, or the word abstain). Rows left empty are ignored. Then run:
  python hand_check.py
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"


def main() -> int:
    rows = {
        r["example_id"]: r
        for r in (
            json.loads(x)
            for x in (DATA / "labelled.jsonl").read_text(encoding="utf-8").split("\n")
            if x.strip()
        )
    }
    checked: list[dict[str, object]] = []
    problems: list[str] = []
    with (DATA / "to_check.csv").open(encoding="utf-8", newline="") as handle:
        for line in csv.DictReader(handle):
            mine = line["your_score"].strip().lower()
            if not mine:
                continue
            row = rows[line["example_id"]]
            if mine == "abstain":
                label: dict[str, object] = {
                    "abstain": True,
                    "rationale": line["your_note"] or "checked by hand",
                }
            else:
                try:
                    value = float(mine)
                except ValueError:
                    problems.append(f"{line['example_id']}: not a number: {mine}")
                    continue
                if not 0 <= value <= 5 or value * 2 != int(value * 2):
                    problems.append(
                        f"{line['example_id']}: score must be 0 to 5 in half points: {mine}"
                    )
                    continue
                draft = row["label"]
                label = {
                    "score": value,
                    "confidence": draft.get("confidence", 0.7),
                    "evidence_ids": draft.get("evidence_ids") or ["E1"],
                    "rationale": line["your_note"] or draft.get("rationale", ""),
                }
            checked.append({**row, "label": label, "checked": True, "label_source": "hand"})
    for p in problems:
        print("PROBLEM", p)
    with (DATA / "checked.jsonl").open("w", encoding="utf-8", newline="\n") as handle:
        for row in checked:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    print(f"{len(checked)} hand-checked rows written to data/checked.jsonl")
    if len(checked) < 60:
        print("WARNING: the course asks for at least 60 hand-checked examples")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
