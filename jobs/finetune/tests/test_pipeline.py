from __future__ import annotations

import json
from typing import Any

import pytest

from finetune_jobs.examples import build_examples
from finetune_jobs.features import available_hours, feature_block
from finetune_jobs.ideas import idea_id, make_idea, valid_idea
from finetune_jobs.jsonl import read_jsonl, write_jsonl
from finetune_jobs.labeler import draft_label, to_training_row
from finetune_jobs.ollama import OllamaError
from finetune_jobs.profiles import PROFILES, profile_for
from finetune_jobs.prompts import SYSTEM, LabelError, user_prompt, validate_label
from finetune_jobs.rubrics import DIMENSIONS, load_rubric, rubric_text
from finetune_jobs.splits import TEST, TRAIN, VAL, bucket, pick_for_checking, split_rows

IDEA = {
    "idea_id": "idea-x-niche-1234",
    "title": "Invoice reminder bot",
    "description": "Sends polite reminders. Works with spreadsheets.",
    "target_user": "freelancers",
    "core_features": ["reminders", "spreadsheet import", "templates"],
    "estimated_hours": 30.0,
}
EVIDENCE = [
    {
        "evidence_id": "ev:a",
        "card_id": "a",
        "source": "hackernews",
        "platform": "hn",
        "snippet": "late invoices are painful",
    },
    {
        "evidence_id": "ev:b",
        "card_id": "b",
        "source": "stackexchange",
        "platform": "stackexchange",
        "snippet": "how to remind clients",
    },
]


def test_all_rubrics_load_and_render() -> None:
    for dim in DIMENSIONS:
        rubric = load_rubric(dim)
        assert rubric["dimension"] == dim
        text = rubric_text(rubric)
        assert "Anchors:" in text
        assert "5:" in text


def test_features_are_computed_in_code() -> None:
    profile = PROFILES[0]  # 5 hours per week for 4 weeks
    assert available_hours(profile) == 20
    feats = feature_block("feasibility", IDEA, profile, EVIDENCE)
    assert feats["hours_ratio"] == 1.5
    assert feats["source_count"] == 2
    assert feats["platform_count"] == 2
    learn = feature_block("learning", IDEA, PROFILES[0], EVIDENCE)
    assert learn["wanted_skills_total"] == 2


def test_prompt_contains_rubric_features_evidence_ids() -> None:
    prompt = user_prompt("demand", IDEA, PROFILES[1], EVIDENCE)
    assert "RUBRIC" in prompt
    assert "[ev:a]" in prompt
    assert "COMPUTED FEATURES" in prompt
    assert "Score the dimension demand." in prompt
    assert "evidence_ids" in SYSTEM
    empty = user_prompt("demand", IDEA, PROFILES[1], [])
    assert "(no evidence found)" in empty


def test_validate_label_accepts_good_and_cleans() -> None:
    good = validate_label(
        {"score": 3.4, "confidence": 0.8123, "evidence_ids": ["ev:a", "ev:a"], "rationale": "ok"},
        {"ev:a", "ev:b"},
    )
    assert good["score"] == 3.5  # rounded to a half point
    assert good["confidence"] == 0.81
    assert good["evidence_ids"] == ["ev:a"]
    assert validate_label({"abstain": True, "rationale": "thin"}, set()) == {
        "abstain": True,
        "rationale": "thin",
    }


@pytest.mark.parametrize(
    "raw",
    [
        {"score": 6, "confidence": 0.5, "evidence_ids": ["ev:a"]},
        {"score": 3, "confidence": 2, "evidence_ids": ["ev:a"]},
        {"score": 3, "confidence": 0.5, "evidence_ids": []},
        {"score": 3, "confidence": 0.5, "evidence_ids": ["ev:zzz"]},
        {"score": "high", "confidence": 0.5, "evidence_ids": ["ev:a"]},
        {"score": True, "confidence": 0.5, "evidence_ids": ["ev:a"]},
        {"confidence": 0.5, "evidence_ids": ["ev:a"]},
    ],
)
def test_validate_label_rejects_rule_breaks(raw: dict[str, Any]) -> None:
    with pytest.raises(LabelError):
        validate_label(raw, {"ev:a"})


def example(evidence: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    ev = EVIDENCE if evidence is None else evidence
    return build_examples([IDEA], lambda q, k: ev)[1]  # demand row is index 0, competition 1


def test_build_examples_one_per_dimension_and_stable_profile() -> None:
    rows = build_examples([IDEA], lambda q, k: EVIDENCE)
    assert [r["dimension"] for r in rows] == DIMENSIONS
    assert len({r["example_id"] for r in rows}) == 6
    assert rows[0]["profile"] == profile_for(IDEA["idea_id"])
    assert all(r["rubric_version"] == "v1" for r in rows)


def test_draft_label_retries_then_succeeds() -> None:
    calls = {"n": 0}

    def chat(messages: list[dict[str, str]]) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] == 1:
            raise OllamaError("boom")
        if calls["n"] == 2:
            return {"score": 3, "confidence": 0.5, "evidence_ids": ["ev:made-up"]}
        return {"score": 3, "confidence": 0.6, "evidence_ids": ["E1"], "rationale": "fine"}

    label = draft_label(example(), chat)
    assert label is not None
    assert label["evidence_ids"] == ["E1"]
    assert calls["n"] == 3


def test_draft_label_gives_up_and_abstains_without_evidence() -> None:
    def bad(messages: list[dict[str, str]]) -> dict[str, Any]:
        return {"nonsense": 1}

    assert draft_label(example(), bad) is None
    abstain = draft_label(example(evidence=[]), bad)
    assert abstain is not None
    assert abstain["abstain"] is True


def test_training_row_reply_is_exactly_the_label() -> None:
    label = {"score": 3.0, "confidence": 0.6, "evidence_ids": ["E1"], "rationale": "fine"}
    row = to_training_row(example(), label, "ollama:test")
    assert row["messages"][-1]["role"] == "assistant"
    assert json.loads(row["messages"][-1]["content"]) == label
    assert row["checked"] is False
    assert row["idea_title"] == IDEA["title"]


def test_idea_validation_and_ids() -> None:
    good = {
        "title": "T",
        "description": "D",
        "target_user": "U",
        "core_features": ["a", "b", "c"],
        "estimated_hours": 40,
    }
    assert valid_idea(good)
    assert not valid_idea({**good, "core_features": ["a"]})
    assert not valid_idea({**good, "estimated_hours": 0})
    assert not valid_idea({**good, "estimated_hours": True})
    assert not valid_idea({**good, "title": " "})
    assert idea_id("a b", "niche", "T") == idea_id("a b", "niche", "T")
    assert idea_id("a b", "niche", "T") != idea_id("a b", "niche", "U")
    made = make_idea("topic", "niche", "x", lambda m: good)
    assert made is not None
    assert made["style"] == "niche"
    assert make_idea("topic", "niche", "x", lambda m: {"title": "only"}) is None


def test_split_is_by_idea_and_stable() -> None:
    rows = [
        {
            "idea_id": f"i{n}",
            "example_id": f"i{n}:{d}",
            "dimension": d,
            "label": {"score": float(n % 6), "confidence": 0.5, "evidence_ids": ["e"]},
        }
        for n in range(200)
        for d in DIMENSIONS
    ]
    parts = split_rows(rows)
    ids = {name: {r["idea_id"] for r in part} for name, part in parts.items()}
    assert (
        not (ids[TRAIN] & ids[VAL]) and not (ids[TRAIN] & ids[TEST]) and not (ids[VAL] & ids[TEST])
    )
    assert sum(len(p) for p in parts.values()) == len(rows)
    assert 100 < len(ids[TRAIN]) < 180
    assert bucket("i7") == bucket("i7")


def test_pick_for_checking_covers_dimensions_and_prefers_held_out() -> None:
    rows = [
        {
            "idea_id": f"i{n}",
            "example_id": f"i{n}:{d}",
            "dimension": d,
            "label": {"score": float(n % 6), "confidence": 0.5, "evidence_ids": ["e"]},
        }
        for n in range(60)
        for d in DIMENSIONS
    ]
    picks = pick_for_checking(rows, 70)
    assert len(picks) == 70
    assert {p["dimension"] for p in picks} == set(DIMENSIONS)
    held_out = sum(1 for p in picks if bucket(p["idea_id"]) != TRAIN)
    assert held_out > len(picks) // 2


def test_jsonl_roundtrip_keeps_unicode_line_separators(tmp_path: Any) -> None:
    path = tmp_path / "x.jsonl"
    rows = [{"a": "line" + chr(0x2028) + "separator", "b": 1}, {"a": "x", "b": 2}]
    write_jsonl(path, rows)
    assert read_jsonl(path) == rows


def test_all_styles_of_one_topic_share_a_split() -> None:
    rows = [
        {"idea_id": f"idea-topic-{t}-{style}-abc{style}", "example_id": f"{t}{style}"}
        for t in range(10)
        for style in ("saturated", "niche", "ambitious")
    ]
    parts = split_rows(rows)
    where: dict[str, set[str]] = {}
    for name, items in parts.items():
        for r in items:
            where.setdefault(r["idea_id"].split("-")[2], set()).add(name)
    assert all(len(v) == 1 for v in where.values())
    assert parts[TEST] and parts[VAL] and parts[TRAIN]
