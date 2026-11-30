"""Split by idea, never by example, so no idea appears in two splits. Pick rows to hand-check."""

from __future__ import annotations

import hashlib
from typing import Any

TRAIN, VAL, TEST = "train", "val", "test"


def topic_of(idea_id: str) -> str:
    """Topic part of an id like idea-<topic>-<style>-<hash>. The three styles of one topic
    share a topic, so they must share a split (otherwise the test set leaks the topic)."""
    parts = idea_id.split("-")
    if len(parts) > 3 and parts[0] == "idea":
        return "-".join(parts[1:-2])
    return idea_id


def bucket(idea_id: str, val: float = 0.1, test: float = 0.15) -> str:
    """Stable split from the topic of the idea id. The same topic always lands in the same split."""
    x = int(hashlib.sha1(f"split:{topic_of(idea_id)}".encode()).hexdigest(), 16) % 10_000 / 10_000
    if x < test:
        return TEST
    if x < test + val:
        return VAL
    return TRAIN


def assign_topics(
    rows: list[dict[str, Any]], val: float = 0.12, test: float = 0.16
) -> dict[str, str]:
    """Rank topics by a stable hash and give whole topics to test, then val, the rest to train.

    A plain hash threshold on about 30 topics can leave val or test with one topic, so the
    topics are ranked instead. Same rows always give the same assignment.
    """
    topics = sorted(
        {topic_of(r["idea_id"]) for r in rows},
        key=lambda t: hashlib.sha1(f"split:{t}".encode()).hexdigest(),
    )
    n_test = max(1, round(len(topics) * test))
    n_val = max(1, round(len(topics) * val))
    out: dict[str, str] = {}
    for i, topic in enumerate(topics):
        out[topic] = TEST if i < n_test else VAL if i < n_test + n_val else TRAIN
    return out


def split_rows(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {TRAIN: [], VAL: [], TEST: []}
    assignment = assign_topics(rows)
    for row in rows:
        out[assignment[topic_of(row["idea_id"])]].append(row)
    return out


def pick_for_checking(rows: list[dict[str, Any]], count: int = 70) -> list[dict[str, Any]]:
    """Pick rows to hand-check: spread over dimensions and over low, middle and high scores.

    Checked rows are taken from the test and validation splits first, so the held out
    numbers rest on hand-checked labels. Abstentions are included too.
    """
    assignment = assign_topics(rows)
    ordered = sorted(
        rows, key=lambda r: (assignment[topic_of(r["idea_id"])] == TRAIN, r["example_id"])
    )
    picked: list[dict[str, Any]] = []
    seen: dict[tuple[str, str], int] = {}
    per_cell = max(1, count // 18)  # six dimensions times three score bands
    for row in ordered:
        label = row["label"]
        band = (
            "abstain"
            if label.get("abstain")
            else ("low" if label["score"] < 2 else "mid" if label["score"] < 3.5 else "high")
        )
        key = (row["dimension"], band)
        if seen.get(key, 0) < per_cell:
            seen[key] = seen.get(key, 0) + 1
            picked.append(row)
    for row in ordered:  # top up to the requested count
        if len(picked) >= count:
            break
        if row not in picked:
            picked.append(row)
    return picked[:count]
