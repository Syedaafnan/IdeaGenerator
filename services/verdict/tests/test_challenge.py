from __future__ import annotations

import pytest
from idea_schemas import DimensionScore, Verdict

from app.engine import ConfigMismatch, EngineError, evaluate, prepare_states
from helpers import D, cfg, make_request, objection


def state(req, dim):
    return prepare_states(req, cfg())[dim]


def test_one_accepted_objection_lowers_score_by_half_and_confidence_by_a_tenth():
    st = state(make_request(objections=[objection(D.FEASIBILITY)]), D.FEASIBILITY)
    assert st.score == pytest.approx(3.5)
    assert st.confidence == pytest.approx(0.7)


def test_two_accepted_objections_lower_score_by_one():
    st = state(make_request(objections=[objection(D.FEASIBILITY)] * 2), D.FEASIBILITY)
    assert st.score == pytest.approx(3.0)
    assert st.confidence == pytest.approx(0.6)


def test_score_penalty_is_capped_at_one_per_dimension():
    st = state(make_request(objections=[objection(D.FEASIBILITY)] * 4), D.FEASIBILITY)
    assert st.score == pytest.approx(3.0)
    assert st.confidence == pytest.approx(0.4)


def test_unaccepted_objections_are_discarded():
    req = make_request(objections=[objection(D.FEASIBILITY, accepted=False)] * 3)
    st = state(req, D.FEASIBILITY)
    assert st.score == 4.0
    assert st.confidence == 0.8


def test_objection_only_touches_its_own_dimension():
    states = prepare_states(make_request(objections=[objection(D.RISK)]), cfg())
    assert states[D.DEMAND].score == 3.5
    assert states[D.RISK].score == pytest.approx(3.0)


def test_score_never_goes_below_zero():
    req = make_request(scores={**{d: 3.5 for d in D}, D.RISK: 0.3}, objections=[objection(D.RISK)])
    assert state(req, D.RISK).score == 0.0


def test_objection_on_abstained_dimension_is_ignored():
    req = make_request(abstain=(D.RISK,), objections=[objection(D.RISK)])
    st = state(req, D.RISK)
    assert st.abstained and st.score is None


def test_accepted_objection_can_change_the_verdict():
    base = evaluate(make_request(), cfg())
    assert base.verdict is Verdict.GO and base.score == 70.5
    challenged = evaluate(make_request(objections=[objection(D.FEASIBILITY)]), cfg())
    assert challenged.score == pytest.approx(68.0)  # 25 x 0.5 / 5 = 2.5 lost, minus rounding
    assert challenged.verdict is Verdict.PIVOT
    assert "ev-obj" in challenged.evidence_ids


def test_unaccepted_objection_does_not_change_the_result():
    base = evaluate(make_request(), cfg())
    same = evaluate(make_request(objections=[objection(D.FEASIBILITY, accepted=False)]), cfg())
    assert same.score == base.score and same.verdict == base.verdict
    assert "ev-obj" not in same.evidence_ids


def test_challenge_feeds_the_duplicate_gate():
    scores = {**{d: 4.0 for d in D}, D.DIFFERENTIATION: 3.0}
    ok = evaluate(make_request(scores=scores, duplicate="Acme"), cfg())
    assert ok.verdict is Verdict.GO
    hit = evaluate(
        make_request(scores=scores, duplicate="Acme", objections=[objection(D.DIFFERENTIATION)]),
        cfg(),
    )
    assert hit.verdict is Verdict.NO_GO
    assert "Acme" in hit.explanation


def test_challenge_lowers_confidence_in_the_result():
    plain = evaluate(make_request(), cfg())
    hit = evaluate(make_request(objections=[objection(D.DEMAND)] * 2), cfg())
    assert hit.confidence < plain.confidence


# ---- input checks --------------------------------------------------------


def test_missing_dimension_is_an_error():
    req = make_request()
    req.scores.pop()
    with pytest.raises(EngineError, match="missing"):
        evaluate(req, cfg())


def test_duplicate_dimension_is_an_error():
    req = make_request()
    req.scores.append(
        DimensionScore(dimension=D.DEMAND, score=1.0, evidence_ids=["e"], rubric_version="r1")
    )
    with pytest.raises(EngineError, match="more than once"):
        evaluate(req, cfg())


def test_pinned_config_version_must_match():
    with pytest.raises(ConfigMismatch):
        evaluate(make_request(config_version="v2"), cfg())
    assert evaluate(make_request(config_version="v1"), cfg()).config_version == "v1"
