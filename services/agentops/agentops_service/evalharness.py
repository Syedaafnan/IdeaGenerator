"""Evaluation harness: confusion matrix of verdicts against what experts said."""

from __future__ import annotations

from pydantic import BaseModel, Field

LABELS = ["GO", "PIVOT", "NO-GO", "INSUFFICIENT EVIDENCE"]


class EvalItem(BaseModel):
    idea_id: str
    expected: str
    predicted: str


class ClassStats(BaseModel):
    label: str
    precision: float
    recall: float
    support: int


class EvalReport(BaseModel):
    total: int
    accuracy: float
    matrix: dict[str, dict[str, int]]
    per_class: list[ClassStats]
    dangerous_go: list[str] = Field(description="Predicted GO where experts said NO-GO")
    missed_go: list[str] = Field(description="Predicted NO-GO where experts said GO")


class CompareReport(BaseModel):
    before: EvalReport
    after: EvalReport
    accuracy_change: float
    dangerous_go_change: int


def _ratio(num: int, den: int) -> float:
    return round(num / den, 4) if den else 0.0


def evaluate(items: list[EvalItem]) -> EvalReport:
    matrix = {e: {p: 0 for p in LABELS} for e in LABELS}
    for item in items:
        if item.expected not in matrix or item.predicted not in LABELS:
            raise ValueError(f"unknown label in {item.idea_id}: {item.expected} / {item.predicted}")
        matrix[item.expected][item.predicted] += 1
    correct = sum(matrix[label][label] for label in LABELS)
    per_class = []
    for label in LABELS:
        predicted_total = sum(matrix[e][label] for e in LABELS)
        actual_total = sum(matrix[label].values())
        per_class.append(
            ClassStats(
                label=label,
                precision=_ratio(matrix[label][label], predicted_total),
                recall=_ratio(matrix[label][label], actual_total),
                support=actual_total,
            )
        )
    return EvalReport(
        total=len(items),
        accuracy=_ratio(correct, len(items)),
        matrix=matrix,
        per_class=per_class,
        dangerous_go=[i.idea_id for i in items if i.expected == "NO-GO" and i.predicted == "GO"],
        missed_go=[i.idea_id for i in items if i.expected == "GO" and i.predicted == "NO-GO"],
    )


def compare(before: list[EvalItem], after: list[EvalItem]) -> CompareReport:
    b, a = evaluate(before), evaluate(after)
    return CompareReport(
        before=b,
        after=a,
        accuracy_change=round(a.accuracy - b.accuracy, 4),
        dangerous_go_change=len(a.dangerous_go) - len(b.dangerous_go),
    )
