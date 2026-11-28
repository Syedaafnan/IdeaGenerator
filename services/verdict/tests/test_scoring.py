from __future__ import annotations

import pytest
from idea_schemas import Goal, Verdict, VerdictConfig

from app.engine import evaluate, overall_confidence, prepare_states, weighted_score
from helpers import D, cfg, make_request, uniform

MIXED = {
    D.DEMAND: 4.0,
    D.COMPETITION: 3.0,
    D.DIFFERENTIATION: 2.0,
    D.FEASIBILITY: 5.0,
    D.RISK: 3.0,
    D.LEARNING: 1.5,
}


def run(**kw):
    return evaluate(make_request(**kw), cfg())


# ---- weights per goal ----------------------------------------------------


@pytest.mark.parametrize(
    "goal,expected",
    [(Goal.STARTUP, 65.5), (Goal.PORTFOLIO, 64.0), (Goal.COURSE, 67.0)],
)
def test_each_goal_uses_its_own_weights(goal, expected):
    r = run(scores=MIXED, goal=goal)
    assert r.score == pytest.approx(expected)
    assert r.verdict is Verdict.PIVOT


def test_default_weights_are_the_spec_presets():
    w = cfg().weights
    order = list(D)
    assert [w[Goal.STARTUP][d] for d in order] == [25, 20, 20, 15, 15, 5]
    assert [w[Goal.PORTFOLIO][d] for d in order] == [15, 15, 15, 25, 10, 20]
    assert [w[Goal.COURSE][d] for d in order] == [10, 10, 15, 35, 10, 20]
    assert all(sum(v.values()) == 100 for v in w.values())


def test_weighted_score_is_sum_of_weight_times_score_over_five():
    assert weighted_score(uniform(5.0), cfg().weights[Goal.STARTUP]) == 100.0
    assert weighted_score(uniform(0.0), cfg().weights[Goal.STARTUP]) == 0.0


# ---- thresholds ----------------------------------------------------------


def test_exactly_t_go_is_go():
    r = run(scores=uniform(3.5))
    assert r.score == 70.0
    assert r.verdict is Verdict.GO


def test_just_below_t_go_is_pivot_naming_weakest():
    r = run(scores=uniform(3.49))
    assert r.score == pytest.approx(69.8)
    assert r.verdict is Verdict.PIVOT
    assert r.weakest_dimension is D.DEMAND  # all equal, first in order


def test_exactly_t_no_is_pivot():
    r = run(scores=uniform(2.5))
    assert r.score == 50.0
    assert r.verdict is Verdict.PIVOT


def test_just_below_t_no_is_no_go():
    r = run(scores=uniform(2.49))
    assert r.score == pytest.approx(49.8)
    assert r.verdict is Verdict.NO_GO


def test_floor_exactly_met_does_not_block_go():
    r = run(scores={**uniform(5.0), D.DEMAND: 1.5})
    assert r.verdict is Verdict.GO


def test_just_below_floor_blocks_go_and_gives_pivot_naming_dimension():
    r = run(scores={**uniform(5.0), D.DEMAND: 1.49})
    assert r.score is not None and r.score >= 70
    assert r.verdict is Verdict.PIVOT
    assert r.weakest_dimension is D.DEMAND
    assert "floor" in r.explanation


def test_floor_breach_names_the_lowest_breaching_dimension():
    r = run(scores={**uniform(5.0), D.COMPETITION: 1.0, D.RISK: 0.5})
    assert r.verdict is Verdict.PIVOT
    assert r.weakest_dimension is D.RISK


def test_learning_is_not_checked_against_the_floor():
    r = run(scores={**uniform(5.0), D.LEARNING: 0.5})
    assert r.verdict is Verdict.GO


def test_floor_breach_with_score_below_t_no_is_no_go():
    r = run(scores={**uniform(2.0), D.DEMAND: 1.0})
    assert r.verdict is Verdict.NO_GO


def test_pivot_names_the_weakest_dimension():
    r = run(scores={**uniform(3.0), D.COMPETITION: 2.0})
    assert r.verdict is Verdict.PIVOT
    assert r.weakest_dimension is D.COMPETITION
    assert "competition" in r.explanation


def test_custom_thresholds_from_config_are_used():
    c = VerdictConfig(version="v9", t_go=60.0, t_no=40.0, floor=1.0)
    r = evaluate(make_request(scores=uniform(3.0)), c)
    assert r.verdict is Verdict.GO
    assert r.config_version == "v9"


# ---- confidence ----------------------------------------------------------


def test_confidence_formula():
    states = prepare_states(make_request(confidences={d: 0.6 for d in D}, sources=3), cfg())
    # 0.7 x 0.6 + 0.3 x min(1, 3/5) = 0.42 + 0.18
    assert overall_confidence(states, 3, cfg()) == pytest.approx(0.60)


def test_confidence_source_part_is_capped_at_one():
    states = prepare_states(make_request(confidences={d: 0.6 for d in D}), cfg())
    assert overall_confidence(states, 5, cfg()) == overall_confidence(states, 50, cfg())
    assert overall_confidence(states, 50, cfg()) == pytest.approx(0.42 + 0.3)


def test_confidence_uses_the_mean_of_all_dimensions():
    conf = {D.DEMAND: 1.0, D.COMPETITION: 0.0}
    states = prepare_states(make_request(confidences={**{d: 0.5 for d in D}, **conf}), cfg())
    assert overall_confidence(states, 5, cfg()) == pytest.approx(0.7 * 0.5 + 0.3)


def test_result_carries_the_confidence():
    r = run(confidences={d: 0.8 for d in D}, sources=5)
    assert r.confidence == pytest.approx(0.86)


def test_confidence_just_below_default_edge_is_insufficient_but_keeps_score():
    # 0.7 x 0.28 + 0.3 = 0.496
    r = run(confidences={d: 0.28 for d in D}, sources=5)
    assert r.confidence == pytest.approx(0.496)
    assert r.verdict is Verdict.INSUFFICIENT
    assert r.score == 70.5
    assert "Confidence" in r.explanation


def test_confidence_just_above_edge_is_decided():
    r = run(confidences={d: 0.3 for d in D}, sources=5)
    assert r.confidence == pytest.approx(0.51)
    assert r.verdict is not Verdict.INSUFFICIENT


def test_confidence_exactly_at_abstain_level_is_decided():
    c = VerdictConfig(version="v1", confidence_score_weight=1.0, confidence_source_weight=0.0)
    r = evaluate(make_request(confidences={d: 0.5 for d in D}), c)
    assert r.confidence == 0.5
    assert r.verdict is not Verdict.INSUFFICIENT


def test_confidence_just_below_exact_edge_is_insufficient():
    c = VerdictConfig(version="v1", confidence_score_weight=1.0, confidence_source_weight=0.0)
    r = evaluate(make_request(confidences={d: 0.49 for d in D}), c)
    assert r.verdict is Verdict.INSUFFICIENT


# ---- result fields -------------------------------------------------------


def test_result_carries_versions_and_evidence_ids():
    r = run()
    assert r.profile_version == 3
    assert r.rubric_version == "r1"
    assert r.config_version == "v1"
    assert r.evidence_ids == sorted(f"ev-{d.value}" for d in D)
