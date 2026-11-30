"""Draft labels with a model. Every draft is validated against the output rules.

Drafts are NOT ground truth. At least 60 are checked by hand (see splits.py) and marked checked.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from finetune_jobs.ollama import OllamaError
from finetune_jobs.prompts import SYSTEM, LabelError, chat_messages, validate_label

ChatFn = Callable[[list[dict[str, str]]], dict[str, Any]]
RETRIES = 2


def draft_label(example: dict[str, Any], chat: ChatFn) -> dict[str, Any] | None:
    """Return a validated label, or None when the model keeps breaking the rules."""
    evidence_ids = {e.get("ref", e["evidence_id"]) for e in example["evidence"]}
    if not evidence_ids:
        return {"abstain": True, "rationale": "No evidence was found for this idea."}
    for _ in range(RETRIES + 1):
        try:
            raw = chat(chat_messages(example["prompt"]))
            return validate_label(raw, evidence_ids)
        except (OllamaError, LabelError):
            continue
    return None


def to_training_row(example: dict[str, Any], label: dict[str, Any], source: str) -> dict[str, Any]:
    """One chat formatted training row. The assistant reply is exactly the JSON label."""
    answer = json.dumps(label, ensure_ascii=False, sort_keys=True)
    return {
        "example_id": example["example_id"],
        "idea_id": example["idea_id"],
        "dimension": example["dimension"],
        "rubric_version": example["rubric_version"],
        "idea_title": example["idea"]["title"],
        "idea_description": example["idea"]["description"],
        "evidence_ids": [e["evidence_id"] for e in example["evidence"]],
        "evidence_refs": {
            e.get("ref", e["evidence_id"]): e["evidence_id"] for e in example["evidence"]
        },
        "evidence_brief": " | ".join(
            f"[{e.get('ref', e['evidence_id'])}] {e['snippet'][:120]}" for e in example["evidence"]
        ),
        "label": label,
        "label_source": source,
        "checked": False,
        "messages": chat_messages(example["prompt"], answer),
    }


__all__ = ["SYSTEM", "draft_label", "to_training_row"]
