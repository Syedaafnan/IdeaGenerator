from __future__ import annotations

import pytest

from ideation_service.clients import GapItem
from ideation_service.debate import IdeaGenerator, fit_score, pick_gaps
from ideation_service.models import DiscoverRequest, DiscoverResponse, IdeationConfig

from .conftest import (
    FakeCritic,
    FakeGaps,
    FakeKb,
    competitors,
    ev,
    hit,
    invoice_gap,
    profile,
)


def run(
    cfg: IdeationConfig,
    kb: FakeKb | None = None,
    critic: FakeCritic | None = None,
    gaps: FakeGaps | None = None,
    **req: object,
) -> DiscoverResponse:
    generator = IdeaGenerator(gaps or FakeGaps(), kb or FakeKb(), critic or FakeCritic(), cfg)
    body: dict[str, object] = {"profile": profile()}
    body.update(req)
    return generator.discover(DiscoverRequest(**body))


def test_ideas_cite_gap_evidence_and_exist(cfg: IdeationConfig) -> None:
    result = run(cfg)
    assert result.ranked
    known = {e.evidence_id for e in invoice_gap().evidence}
    for r in result.ranked:
        assert r.gap_evidence_ids and set(r.gap_evidence_ids) <= known
        assert {e.evidence_id for e in r.evidence} >= set(r.gap_evidence_ids)
        assert r.idea.core_features and r.idea.estimated_hours
        assert r.gap_id == "gap:invoice"
    assert result.profile_version == 3 and result.analysis_version == "abc123"
    assert result.config_version == cfg.version


def test_idea_text_comes_from_the_complaints(cfg: IdeationConfig) -> None:
    result = run(cfg)
    titles = " | ".join(r.idea.title for r in result.ranked)
    assert "send invoice reminders" in titles
    assert all(r.idea.target_user == "freelancers" for r in result.ranked)


def test_no_competitors_means_one_round_and_the_idea_survives(cfg: IdeationConfig) -> None:
    result = run(cfg)
    assert result.rounds_used == 1 and not result.dropped
    for r in result.ranked:
        assert [x.action for x in r.debate] == ["kept"]


def test_competitors_make_the_idea_narrow_then_survive(cfg: IdeationConfig) -> None:
    result = run(cfg, kb=FakeKb(competitors(3)))
    assert result.rounds_used == 3
    first = next(r for r in result.ranked if "send invoice reminders" in r.idea.title)
    assert [x.action for x in first.debate] == ["revised", "revised", "kept"]
    assert "(focus:" in first.idea.title
    assert first.idea.title.count("(focus:") == 2
    # the competitors found in earlier rounds are named with their evidence
    first_round = first.debate[0]
    assert first_round.competitors == 3
    assert any(o.accepted and o.evidence_ids for o in first_round.objections)


def test_idea_covered_by_many_products_is_dropped_with_evidence(cfg: IdeationConfig) -> None:
    long_text = "send invoice reminders freelancers clients payment automatic"
    gap = invoice_gap(
        evidence=[
            ev(
                "hn:9",
                "hackernews",
                "How do I send invoice reminders freelancers payment",
                "Spreadsheet whatsapp nudges would help.",
            )
        ]
    )
    kb = FakeKb(competitors(3, long_text))
    result = run(cfg, kb=kb, gaps=FakeGaps([gap]))
    assert not result.ranked
    assert result.note
    dropped = result.dropped[0]
    assert dropped.round == 3 and "after 3 rounds" in dropped.reason
    assert dropped.objection_evidence_ids and all(
        i.startswith("ev:gh:") for i in dropped.objection_evidence_ids
    )


def test_rounds_are_capped_by_the_request(cfg: IdeationConfig) -> None:
    result = run(cfg, kb=FakeKb(competitors(3)), rounds=1)
    assert result.rounds_used == 1
    assert result.dropped and all(d.round == 1 for d in result.dropped)
    assert not any("send invoice reminders" in r.idea.title for r in result.ranked)


def test_debate_never_exceeds_three_rounds(cfg: IdeationConfig) -> None:
    result = run(cfg, kb=FakeKb(competitors(3)))
    assert all(len(r.debate) <= 3 for r in result.ranked)
    assert all(d.round <= 3 for d in result.dropped)
    with pytest.raises(ValueError):
        DiscoverRequest(profile=profile(), rounds=4)


def test_idea_dropped_when_no_differentiator_is_left(cfg: IdeationConfig) -> None:
    text = "send invoice reminders freelancers payment automatic spreadsheet whatsapp nudges"
    gap = invoice_gap(
        evidence=[ev("hn:9", "hackernews", "How do I send invoice reminders freelancers")]
    )
    result = run(cfg, kb=FakeKb(competitors(3, text)), gaps=FakeGaps([gap]))
    assert not result.ranked
    assert "no differentiator is left" in result.dropped[0].reason
    assert result.dropped[0].round == 1


def test_objections_the_critic_rejects_do_not_defeat_an_idea(cfg: IdeationConfig) -> None:
    result = run(cfg, kb=FakeKb(competitors(3)), critic=FakeCritic(accept_all=False))
    assert result.ranked and not result.dropped
    assert all(not o.accepted for r in result.ranked for x in r.debate for o in x.objections)


def test_ideas_too_big_for_the_hours_are_dropped(cfg: IdeationConfig) -> None:
    result = run(cfg, profile=profile(hours=3, weeks=10))  # 30 hours, one feature needs 45
    assert not result.ranked
    assert result.dropped and all(d.round == 0 for d in result.dropped)
    assert all("hours" in d.reason for d in result.dropped)


def test_features_are_trimmed_to_fit_the_hours(cfg: IdeationConfig) -> None:
    small = run(cfg, profile=profile(hours=5, weeks=12))  # 60 hours
    assert small.ranked
    for r in small.ranked:
        assert (r.idea.estimated_hours or 0) <= 60
        assert len(r.idea.core_features) == 1
    big = run(cfg, profile=profile(hours=20, weeks=12))
    assert max(len(r.idea.core_features) for r in big.ranked) > 1


def test_complaints_from_the_kb_become_cited_features(cfg: IdeationConfig) -> None:
    extra = hit("se:77", "stackexchange", "How to send invoice reminders by email automatically")
    result = run(cfg, kb=FakeKb([extra]), profile=profile(hours=20, weeks=12))
    cited = [r for r in result.ranked if "ev:se:77" in r.extra_evidence_ids]
    assert cited
    assert any("email" in f.lower() for r in cited for f in r.idea.core_features) or all(
        len(r.idea.core_features) == cfg.max_features for r in cited
    )


def test_risk_objection_is_kept_but_does_not_drop_the_idea(cfg: IdeationConfig) -> None:
    risky = invoice_gap(
        evidence=[
            ev(
                "hn:1",
                "hackernews",
                "Ask HN: how do I send invoice reminders?",
                "GDPR privacy rules worry me for client emails.",
            ),
        ]
    )
    result = run(cfg, gaps=FakeGaps([risky]))
    assert result.ranked
    risk = [o for o in result.ranked[0].objections if o.dimension.value == "risk"]
    assert risk and risk[0].accepted and risk[0].evidence_ids == ["ev:hn:1"]


def test_no_gap_means_no_ideas_and_a_clear_note(cfg: IdeationConfig) -> None:
    result = run(cfg, gaps=FakeGaps([]))
    assert result.ranked == [] and result.note and "gap" in result.note
    weak = invoice_gap(meets_evidence_gate=False)
    result = run(cfg, gaps=FakeGaps([weak]))
    assert result.ranked == [] and result.gaps_considered == []


def test_niche_hint_filters_gaps(cfg: IdeationConfig) -> None:
    other = invoice_gap(gap_id="gap:habit", niche_name="habit, tracking", summary="habits")
    gaps = FakeGaps([invoice_gap(), other])
    only = run(cfg, gaps=gaps, niche_hint="habit")
    assert only.gaps_considered == ["gap:habit"]
    assert run(cfg, gaps=gaps, niche_hint="blockchain").ranked == []


def test_pick_gaps_prefers_interests_then_score() -> None:
    a = invoice_gap(gap_id="gap:a", niche_name="travel, planning", summary="s", gap_score=0.9)
    b = invoice_gap(gap_id="gap:b", niche_name="invoice, tax", summary="s", gap_score=0.4)
    c = invoice_gap(gap_id="gap:c", niche_name="meal, food", summary="s", gap_score=0.6)
    picked = pick_gaps([a, b, c], profile(interests=["invoice"]), None, 2)
    assert [g.gap_id for g in picked] == ["gap:b", "gap:a"]


def test_results_are_ranked_and_limited(cfg: IdeationConfig) -> None:
    result = run(cfg, max_ideas=2)
    scores = [r.fit_score for r in result.ranked]
    assert len(result.ranked) == 2 and scores == sorted(scores, reverse=True)
    assert all(0 <= s <= 1 for s in scores)


def test_fit_score_rewards_interest_and_spare_hours(cfg: IdeationConfig) -> None:
    gap: GapItem = invoice_gap()
    base = run(cfg).ranked[0]
    from ideation_service.models import Draft

    draft = Draft(
        idea=base.idea,
        gap_id=gap.gap_id,
        niche_name=gap.niche_name,
        gap_score=gap.gap_score,
        problem="x",
        keywords=[],
        gap_evidence_ids=base.gap_evidence_ids,
    )
    evidence = {e.evidence_id: e for e in gap.evidence}
    liked = fit_score(draft, gap, profile(interests=["invoice"]), evidence)
    other = fit_score(draft, gap, profile(interests=["travel"]), evidence)
    assert liked > other


def test_same_request_gives_the_same_answer(cfg: IdeationConfig) -> None:
    a = run(cfg, kb=FakeKb(competitors(3)))
    b = run(cfg, kb=FakeKb(competitors(3)))
    assert a.model_dump() == b.model_dump()


def test_trace_names_every_agent(cfg: IdeationConfig) -> None:
    result = run(cfg, kb=FakeKb(competitors(3)))
    assert {t.agent for t in result.trace} == {"gap_analyst", "ideator", "skeptic", "critic"}


def test_cards_that_do_not_mention_the_niche_are_not_used(cfg: IdeationConfig) -> None:
    gap = invoice_gap(
        evidence=[
            ev("hn:1", "hackernews", "Ask HN: how do I send invoice reminders?"),
            ev("hn:2", "hackernews", "Burn thousands of cloud credits in two weeks"),
        ]
    )
    result = run(cfg, gaps=FakeGaps([gap]))
    assert result.ranked
    used = {i for r in result.ranked for i in r.gap_evidence_ids}
    assert used == {"ev:hn:1"}
    assert all("cloud credits" not in f for r in result.ranked for f in r.idea.core_features)


def test_orchestrator_contract_names_and_plain_ideas(cfg: IdeationConfig) -> None:
    """M3 sends niche and count, and reads ideas as a list of shared Idea objects."""
    from idea_schemas import Idea

    generator = IdeaGenerator(FakeGaps(), FakeKb(), FakeCritic(), cfg)
    request = DiscoverRequest.model_validate(
        {"profile": profile(), "niche": "invoice", "count": 2, "budget_usd": 1.0}
    )
    assert request.niche_hint == "invoice" and request.max_ideas == 2
    result = generator.discover(request)
    assert len(result.ideas) == len(result.ranked) == 2
    wire = result.model_dump(mode="json")
    for plain, rich in zip(wire["ideas"], wire["ranked"], strict=True):
        assert Idea.model_validate(plain).idea_id == rich["idea"]["idea_id"]
        assert ":" not in plain["idea_id"]  # M2 refuses ":" in ids
