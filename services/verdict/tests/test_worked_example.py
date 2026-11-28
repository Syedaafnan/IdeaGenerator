"""Worked example from the project description, section 5.4 (goal Portfolio)."""

from __future__ import annotations

import pytest
from idea_schemas import Goal, Verdict

from app.engine import DimState, decide, shift_weight, weighted_score
from helpers import EXAMPLE_SCORES, D, cfg, make_request

WEIGHTS = cfg().weights[Goal.PORTFOLIO]


def test_step_1_weighted_sum_and_first_result():
    parts = [WEIGHTS[d] * EXAMPLE_SCORES[d] for d in D]
    assert parts == [52.5, 30, 45, 100, 35, 90]
    assert sum(parts) == 352.5
    assert weighted_score(EXAMPLE_SCORES, WEIGHTS) == 70.5

    from app.engine import evaluate

    r = evaluate(make_request(), cfg())
    assert r.score == 70.5
    assert r.verdict is Verdict.GO


def test_step_2_lowering_feasibility_weight_flips_to_pivot_so_borderline():
    shifted = shift_weight(WEIGHTS, D.FEASIBILITY, 0.8)
    assert shifted is not None
    assert shifted[D.FEASIBILITY] == pytest.approx(20.0)
    assert weighted_score(EXAMPLE_SCORES, shifted) == pytest.approx(69.87, abs=0.01)
    assert round(weighted_score(EXAMPLE_SCORES, shifted), 1) == 69.9

    from app.engine import evaluate

    r = evaluate(make_request(), cfg())
    assert r.verdict is Verdict.GO and r.borderline
    flip = next(f for f in r.flips if f.change.startswith("feasibility weight -20%"))
    assert flip.verdict is Verdict.PIVOT


def test_step_3_raising_competition_to_three_gives_73_5_and_stays_go_under_the_same_shift():
    better = {**EXAMPLE_SCORES, D.COMPETITION: 3.0}
    assert weighted_score(better, WEIGHTS) == pytest.approx(73.5)
    shifted = shift_weight(WEIGHTS, D.FEASIBILITY, 0.8)
    assert shifted is not None
    assert weighted_score(better, shifted) == pytest.approx(73.07, abs=0.01)
    assert round(weighted_score(better, shifted), 1) == 73.1

    # Through the whole engine: stable GO, no flips.
    from app.engine import evaluate

    r = evaluate(make_request(scores=better, confidences={D.RISK: 0.5}), cfg())
    assert r.score == pytest.approx(73.5)
    assert r.verdict is Verdict.GO
    assert r.borderline is False and r.flips == []


def test_decide_on_the_example_states():
    states = {d: DimState(EXAMPLE_SCORES[d], 0.8, False) for d in D}
    req = make_request()
    out = decide(states, WEIGHTS, req.gate_facts, req.profile, cfg())
    assert out.verdict is Verdict.GO and out.score == 70.5
