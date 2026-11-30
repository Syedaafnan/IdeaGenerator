"""Build unlabelled examples: one per idea and dimension, with retrieved evidence and features."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from finetune_jobs.profiles import profile_for
from finetune_jobs.prompts import user_prompt
from finetune_jobs.rubrics import DIMENSIONS, load_rubric

# search(query, k) returns evidence dicts: evidence_id, card_id, source, platform, snippet
SearchFn = Callable[[str, int], list[dict[str, Any]]]

EVIDENCE_PER_EXAMPLE = 6
SNIPPET_CHARS = 280


def idea_query(idea: dict[str, Any]) -> str:
    return f"{idea['title']}. {idea['description']}"[:480]  # the knowledge base accepts 500


def build_examples(ideas: list[dict[str, Any]], search: SearchFn) -> list[dict[str, Any]]:
    rubrics = {d: load_rubric(d) for d in DIMENSIONS}
    examples: list[dict[str, Any]] = []
    for idea in ideas:
        profile = profile_for(idea["idea_id"])
        # Short references (E1, E2, ...) are what the scorer sees and answers with. Long ids are
        # easy for a small model to mangle. The scorer service maps a reference back to the
        # real evidence id through `evidence_id`.
        evidence = [
            {**e, "ref": f"E{n}", "snippet": e["snippet"][:SNIPPET_CHARS]}
            for n, e in enumerate(search(idea_query(idea), EVIDENCE_PER_EXAMPLE), start=1)
        ]
        for dim in DIMENSIONS:
            examples.append(
                {
                    "example_id": f"{idea['idea_id']}:{dim}",
                    "idea_id": idea["idea_id"],
                    "dimension": dim,
                    "rubric_version": rubrics[dim]["version"],
                    "idea": idea,
                    "profile": profile,
                    "evidence": evidence,
                    "prompt": user_prompt(dim, idea, profile, evidence, rubrics[dim]),
                }
            )
    return examples
