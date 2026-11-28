from __future__ import annotations

import pytest
from idea_schemas import Goal, Verdict

from app.engine import DimState, evaluate, sensitivity, shift_weight
from helpers import D, cfg, make_request, uniform

PORTFOLIO = cfg().weights[Goal.PORTFOLIO]


def run(**kw):
    return evaluate(make_request(**kw), cfg())


# ---- weight shifting -----------------------------------------------------


def test_shift_weight_shares_the_difference_in_proportion():
    w = shift_weight(PORTFOLIO, D.FEASIBILITY, 0.8)
    assert w is not None
    assert w[D.FEASIBILITY] == pytest.approx(20.0)
    assert sum(w.values()) == pytest.approx(100.0)
    # others scale by 80/75
    assert w[D.DEMAND] == pytest.approx(15 * 80 / 75)
    assert w[D.LEARNING] == pytest.approx(20 * 80 / 75)


def test_shift_weight_up():
    w = shift_weight(PORTFOLIO, D.RISK, 1.2)
    assert w is not None
    assert w[D.RISK] == pytest.approx(12.0)
    assert sum(w.values()) == pytest.approx(100.0)


def test_shift_weight_zero_weight_cannot_move():
    zero = {**PORTFOLIO, D.RISK: 0.0, D.DEMAND: 25.0}
    assert shift_weight(zero, D.RISK, 1.2) is None


# ---- sensitivity ---------------------------------------------------------


def test_stable_verdict_has_no_flips_and_is_not_borderline():
    r = run(scores=uniform(5.0))
    assert r.verdict is Verdict.GO
    assert r.flips == []
    assert r.borderline is False


def test_stable_no_go_is_not_borderline():
    r = run(scores=uniform(1.0))
    assert r.verdict is Verdict.NO_GO
    assert not r.borderline


def test_borderline_go_lists_what_flips_it():
    r = run()
    assert r.verdict is Verdict.GO
    assert r.borderline is True
    changes = {f.change: f.verdict for f in r.flips}
    assert changes["feasibility weight -20% (25 to 20)"] is Verdict.PIVOT
    assert all(v is Verdict.PIVOT for v in changes.values())
    # weight runs that do not flip are not listed
    assert not any(c.startswith("risk weight") for c in changes)


def test_borderline_is_in_the_explanation():
    assert "BORDERLINE" in run().explanation


def test_least_confident_score_is_moved_by_one_both_ways():
    r = run(confidences={D.RISK: 0.5})
    flips = {f.change for f in r.flips}
    assert "least confident score (risk) -1 (3.5 to 2.5)" in flips
    assert not any("(risk) +1" in c for c in flips)  # +1 keeps GO


def test_least_confident_tie_goes_to_the_first_dimension():
    r = run()
    assert any("least confident score (demand)" in f.change for f in r.flips)


def test_least_confident_plus_one_is_clamped_at_five():
    states = {d: DimState(5.0, 0.9, False) for d in D}
    states[D.DEMAND] = DimState(5.0, 0.1, False)
    r = make_request(scores=uniform(5.0))
    flips = sensitivity(states, PORTFOLIO, r.gate_facts, r.profile, cfg(), Verdict.GO)
    assert flips == []  # +1 cannot go above 5, -1 keeps GO


def test_sensitivity_can_flip_a_pivot_to_go():
    # 69.6 is PIVOT, but giving the strong Feasibility score more weight reaches GO.
    scores = {**uniform(3.0), D.FEASIBILITY: 5.0, D.LEARNING: 2.9}
    r = run(scores=scores)
    assert r.verdict is Verdict.PIVOT
    assert r.borderline
    assert any(f.verdict is Verdict.GO for f in r.flips)


# ---- what-if -------------------------------------------------------------


def test_what_if_for_a_stable_go_is_none():
    assert run(scores=uniform(5.0)).what_if is None


def test_what_if_for_insufficient_evidence_is_none():
    assert run(sources=1).what_if is None


def test_what_if_for_a_gate_failure_that_a_score_cannot_fix_is_none():
    assert run(est_hours=999).what_if is None
    assert run(blockers=["x"]).what_if is None


def test_what_if_for_borderline_go_finds_the_smallest_stable_step():
    r = run(confidences={D.RISK: 0.5})
    w = r.what_if
    assert w is not None
    assert (w.dimension, w.from_score, w.to_score) == (D.COMPETITION, 2.0, 2.5)
    assert w.resulting_verdict is Verdict.GO
    assert w.resulting_score == pytest.approx(72.0)


def test_what_if_pivot_to_go():
    r = run(scores=uniform(3.4))
    assert r.verdict is Verdict.PIVOT and r.score == pytest.approx(68.0)
    w = r.what_if
    assert w is not None
    # +0.5 on a 15 weight gives 1.5 points (not enough), on feasibility 2.5 points (enough)
    assert (w.dimension, w.from_score, w.to_score) == (D.FEASIBILITY, 3.4, 3.9)
    assert w.resulting_verdict is Verdict.GO
    assert w.resulting_score == pytest.approx(70.5)


def test_what_if_no_go_to_pivot_uses_the_smallest_change():
    r = run(scores=uniform(2.0))
    assert r.verdict is Verdict.NO_GO and r.score == pytest.approx(40.0)
    w = r.what_if
    assert w is not None
    assert (w.dimension, w.from_score, w.to_score) == (D.FEASIBILITY, 2.0, 4.0)
    assert w.resulting_verdict is Verdict.PIVOT
    assert w.resulting_score == pytest.approx(50.0)


def test_what_if_never_exceeds_five():
    r = run(scores={**uniform(2.0), D.FEASIBILITY: 4.8})
    if r.what_if is not None:
        assert r.what_if.to_score <= 5.0


def test_what_if_for_duplicate_gate_failure_raises_differentiation():
    scores = {**{d: 4.0 for d in D}, D.DIFFERENTIATION: 2.5}
    r = run(scores=scores, duplicate="Acme")
    assert r.verdict is Verdict.NO_GO
    w = r.what_if
    assert w is not None
    assert (w.dimension, w.from_score, w.to_score) == (D.DIFFERENTIATION, 2.5, 3.0)
    assert w.resulting_verdict is Verdict.GO
