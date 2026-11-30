from __future__ import annotations

import pytest
from idea_schemas import GateName, Verdict

from app.engine import evaluate
from helpers import D, cfg, make_request


def run(**kw):
    return evaluate(make_request(**kw), cfg())


def gate(result, name):
    return next(g for g in result.gates if g.gate == name)


# ---- evidence gate -------------------------------------------------------


def test_evidence_gate_passes_with_three_sources_on_two_platforms():
    r = run(sources=3, platforms=2)
    assert gate(r, GateName.EVIDENCE).passed
    assert r.verdict is Verdict.GO


def test_evidence_gate_fails_on_two_sources():
    r = run(sources=2, platforms=2)
    assert r.verdict is Verdict.INSUFFICIENT
    assert not gate(r, GateName.EVIDENCE).passed
    assert r.score is None
    assert "2 sources" in r.explanation


def test_evidence_gate_fails_on_one_platform():
    r = run(sources=5, platforms=1)
    assert r.verdict is Verdict.INSUFFICIENT
    assert not gate(r, GateName.EVIDENCE).passed
    assert r.score is None


# ---- feasibility gate ----------------------------------------------------


def test_feasibility_gate_passes_at_exactly_available_hours():
    r = run(est_hours=60, weekly_hours=10, weeks=6)
    assert gate(r, GateName.FEASIBILITY).passed
    assert r.verdict is Verdict.GO


def test_feasibility_gate_fails_and_states_the_gap():
    r = run(est_hours=75, weekly_hours=10, weeks=6)
    assert r.verdict is Verdict.NO_GO
    g = gate(r, GateName.FEASIBILITY)
    assert not g.passed
    assert "gap 15 h" in g.detail
    assert "gap 15 h" in r.explanation
    assert r.score is None


def test_feasibility_gate_fails_just_over_the_limit():
    r = run(est_hours=60.5, weekly_hours=10, weeks=6)
    assert r.verdict is Verdict.NO_GO
    assert "gap 0.5 h" in gate(r, GateName.FEASIBILITY).detail


# ---- risk gate -----------------------------------------------------------


def test_risk_gate_passes_without_blockers():
    assert gate(run(), GateName.RISK).passed


def test_risk_gate_fails_and_names_every_blocker():
    r = run(blockers=["health data", "scraping a site that forbids it"])
    assert r.verdict is Verdict.NO_GO
    assert not gate(r, GateName.RISK).passed
    assert "health data" in r.explanation
    assert "scraping a site that forbids it" in r.explanation
    assert r.score is None


# ---- duplicate gate ------------------------------------------------------


def test_duplicate_gate_passes_when_no_duplicate():
    scores = {**{d: 3.5 for d in D}, D.DIFFERENTIATION: 0.5}
    r = run(scores=scores)
    assert gate(r, GateName.DUPLICATE).passed


def test_duplicate_gate_fails_below_differentiation_three_and_names_product():
    scores = {**{d: 4.0 for d in D}, D.DIFFERENTIATION: 2.9}
    r = run(scores=scores, duplicate="Acme Notes")
    assert r.verdict is Verdict.NO_GO
    assert not gate(r, GateName.DUPLICATE).passed
    assert "Acme Notes" in r.explanation
    assert r.score is None


def test_duplicate_gate_passes_at_exactly_differentiation_three():
    scores = {**{d: 4.0 for d in D}, D.DIFFERENTIATION: 3.0}
    r = run(scores=scores, duplicate="Acme Notes")
    assert gate(r, GateName.DUPLICATE).passed
    assert r.verdict is Verdict.GO


def test_duplicate_gate_cannot_be_judged_when_differentiation_abstained():
    r = run(duplicate="Acme Notes", abstain=(D.DIFFERENTIATION,))
    assert r.verdict is Verdict.INSUFFICIENT
    assert not gate(r, GateName.DUPLICATE).passed
    assert "differentiation" in r.explanation


# ---- order and scoring only after gates ----------------------------------


def test_gates_run_in_order_evidence_first():
    r = run(sources=1, est_hours=999, blockers=["x"], duplicate="Y")
    assert r.verdict is Verdict.INSUFFICIENT
    assert [g.gate for g in r.gates] == [GateName.EVIDENCE]


def test_gates_run_in_order_feasibility_before_risk():
    r = run(est_hours=999, blockers=["x"], duplicate="Y")
    assert r.verdict is Verdict.NO_GO
    assert [g.gate for g in r.gates] == [GateName.EVIDENCE, GateName.FEASIBILITY]
    assert "Feasibility" in r.explanation


def test_gates_run_in_order_risk_before_duplicate():
    scores = {**{d: 4.0 for d in D}, D.DIFFERENTIATION: 1.0}
    r = run(scores=scores, blockers=["x"], duplicate="Y")
    assert [g.gate for g in r.gates][-1] == GateName.RISK
    assert "Risk" in r.explanation


def test_all_gates_listed_when_all_pass():
    r = run()
    assert [g.gate for g in r.gates] == [
        GateName.EVIDENCE,
        GateName.FEASIBILITY,
        GateName.RISK,
        GateName.DUPLICATE,
    ]
    assert all(g.passed for g in r.gates)
    assert r.score is not None


def test_failed_gate_means_no_score_no_flips_and_no_borderline():
    r = run(est_hours=999)
    assert r.score is None
    assert r.flips == []
    assert r.borderline is False


# ---- abstain -------------------------------------------------------------


def test_abstained_dimension_gives_insufficient_evidence_naming_it():
    r = run(abstain=(D.RISK,))
    assert r.verdict is Verdict.INSUFFICIENT
    assert "risk" in r.explanation
    assert r.score is None


def test_several_abstained_dimensions_are_all_named():
    r = run(abstain=(D.DEMAND, D.LEARNING))
    assert r.verdict is Verdict.INSUFFICIENT
    assert "demand" in r.explanation and "learning" in r.explanation


def test_gate_failure_beats_abstain():
    r = run(abstain=(D.RISK,), est_hours=999)
    assert r.verdict is Verdict.NO_GO


@pytest.mark.parametrize("sources,platforms", [(3, 2), (4, 3)])
def test_evidence_gate_boundary_variants_pass(sources, platforms):
    assert gate(run(sources=sources, platforms=platforms), GateName.EVIDENCE).passed
