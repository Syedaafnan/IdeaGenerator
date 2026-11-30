from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agentops_service import budgets, registry, tracing
from agentops_service.db import Db
from agentops_service.drift import DriftRequest, drift_report, psi
from agentops_service.evalharness import EvalItem, compare, evaluate
from agentops_service.main import create_app
from agentops_service.replay import main as replay_main

T0 = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


@pytest.fixture
def db(tmp_path: Path) -> Db:
    return Db(str(tmp_path / "ops.db"))


def entry(
    run: str,
    step: str,
    agent: str,
    secs: int,
    cost: float = 0.0,
    error: str | None = None,
    parent: str | None = None,
) -> tracing.TraceEntry:
    return tracing.TraceEntry(
        run_id=run,
        step_id=step,
        parent_step_id=parent,
        agent=agent,
        kind="llm_call",
        input_hash="h",
        output_summary=f"{agent} done",
        evidence_ids=["ev:1"],
        cost_usd=cost,
        latency_ms=100 + secs,
        error=error,
        started_at=T0 + timedelta(seconds=secs),
        input={"q": "x"},
        output={"a": 1},
    )


def test_trace_store_order_and_idempotence(db: Db) -> None:
    assert tracing.add_trace(db, entry("r1", "s2", "scorer", 2)) is True
    assert tracing.add_trace(db, entry("r1", "s1", "retriever", 1)) is True
    assert tracing.add_trace(db, entry("r1", "s1", "retriever", 1)) is False  # duplicate step
    trace = tracing.get_trace(db, "r1")
    assert [s.step_id for s in trace.steps] == ["s1", "s2"]  # ordered by time
    assert trace.steps[0].input == {"q": "x"}  # full input kept for replay


def test_run_summary(db: Db) -> None:
    tracing.add_trace(db, entry("r1", "s1", "retriever", 1, cost=0.01))
    tracing.add_trace(db, entry("r1", "s2", "scorer", 2, cost=0.02, error="bad json"))
    (summary,) = tracing.list_runs(db)
    assert summary.steps == 2
    assert summary.cost_usd == pytest.approx(0.03)
    assert summary.errors == 1
    assert summary.agents == ["retriever", "scorer"]


def test_replay_lines_show_order_errors_and_evidence(db: Db) -> None:
    tracing.add_trace(db, entry("r1", "s1", "retriever", 1))
    tracing.add_trace(db, entry("r1", "s2", "scorer", 2, error="bad json", parent="s1"))
    text = "\n".join(tracing.replay_lines(tracing.get_trace(db, "r1")))
    assert text.index("retriever") < text.index("scorer")
    assert "ERROR bad json" in text
    assert "(after s1)" in text
    assert "evidence: ev:1" in text


def test_replay_command(
    db: Db, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    tracing.add_trace(db, entry("r9", "s1", "retriever", 1))
    monkeypatch.setenv("AGENTOPS_DB", str(tmp_path / "ops.db"))
    assert replay_main(["r9"]) == 0
    assert "retriever" in capsys.readouterr().out
    assert replay_main(["nope"]) == 1
    assert replay_main([]) == 2


def test_budget_states_and_approval(db: Db) -> None:
    assert budgets.budget_status(db, "r1").state == "ok"
    assert budgets.budget_status(db, "r1").limit_usd is None
    budgets.set_budget(db, "r1", 1.0)
    tracing.add_trace(db, entry("r1", "s1", "a", 1, cost=0.5))
    assert budgets.budget_status(db, "r1").state == "ok"
    tracing.add_trace(db, entry("r1", "s2", "a", 2, cost=0.35))
    assert budgets.budget_status(db, "r1").state == "warning"
    tracing.add_trace(db, entry("r1", "s3", "a", 3, cost=0.15))
    status = budgets.budget_status(db, "r1")
    assert status.state == "needs_approval"
    assert status.remaining_usd == pytest.approx(0.0)
    assert budgets.approve_extra(db, "r1", 0.5) is True
    after = budgets.budget_status(db, "r1")
    assert after.state == "ok"
    assert after.effective_limit_usd == pytest.approx(1.5)
    assert budgets.approve_extra(db, "unknown", 1.0) is False


def test_registry_versions_and_dedupe(db: Db) -> None:
    first, new1 = registry.publish(db, "rubric", "demand", registry.RegistryIn(content="v1 text"))
    same, new2 = registry.publish(db, "rubric", "demand", registry.RegistryIn(content="v1 text"))
    second, new3 = registry.publish(
        db, "rubric", "demand", registry.RegistryIn(content="v2 text", note="tighter")
    )
    assert (first.version, new1) == (1, True)
    assert (same.version, new2) == (1, False)  # identical content is not a new version
    assert (second.version, new3) == (2, True)
    assert registry.get(db, "rubric", "demand") == second
    assert registry.get(db, "rubric", "demand", 1) == first
    assert registry.get(db, "prompt", "demand") is None  # kinds are separate
    assert [v.version for v in registry.versions(db, "rubric", "demand")] == [1, 2]
    assert registry.names(db, "rubric") == ["demand"]
    assert first.sha256 != second.sha256


def test_confusion_matrix_and_dangerous_go() -> None:
    items = [
        EvalItem(idea_id="a", expected="GO", predicted="GO"),
        EvalItem(idea_id="b", expected="NO-GO", predicted="GO"),
        EvalItem(idea_id="c", expected="NO-GO", predicted="NO-GO"),
        EvalItem(idea_id="d", expected="GO", predicted="NO-GO"),
        EvalItem(idea_id="e", expected="PIVOT", predicted="PIVOT"),
    ]
    rep = evaluate(items)
    assert rep.total == 5
    assert rep.accuracy == 0.6
    assert rep.matrix["NO-GO"]["GO"] == 1
    assert rep.dangerous_go == ["b"]
    assert rep.missed_go == ["d"]
    go = next(c for c in rep.per_class if c.label == "GO")
    assert go.precision == 0.5
    assert go.recall == 0.5


def test_unknown_label_rejected() -> None:
    with pytest.raises(ValueError):
        evaluate([EvalItem(idea_id="x", expected="MAYBE", predicted="GO")])


def test_before_after_compare() -> None:
    before = [
        EvalItem(idea_id="a", expected="NO-GO", predicted="GO"),
        EvalItem(idea_id="b", expected="GO", predicted="GO"),
    ]
    after = [
        EvalItem(idea_id="a", expected="NO-GO", predicted="NO-GO"),
        EvalItem(idea_id="b", expected="GO", predicted="GO"),
    ]
    rep = compare(before, after)
    assert rep.accuracy_change == 0.5
    assert rep.dangerous_go_change == -1


def test_psi_identical_is_zero_and_shift_is_flagged() -> None:
    same, _ = psi({"a": 50, "b": 50}, {"a": 500, "b": 500})
    assert same == pytest.approx(0.0, abs=1e-6)
    shifted, worst = psi({"a": 50, "b": 50}, {"a": 90, "b": 10})
    assert shifted > 0.25
    assert worst in {"a", "b"}


def test_drift_report_levels() -> None:
    rep = drift_report(
        DriftRequest(
            baseline={"source": {"hn": 50, "gh": 50}, "niche": {"x": 10}, "gone": {"q": 1}},
            current={"source": {"hn": 95, "gh": 5}, "niche": {"x": 10}},
        )
    )
    by = {d.dimension: d for d in rep.dimensions}
    assert by["source"].level == "major"
    assert by["source"].biggest_shift is not None
    assert by["niche"].level == "stable"
    assert rep.overall == "major"
    assert rep.missing_in_current == ["gone"]


def test_api_end_to_end(db: Db) -> None:
    client = TestClient(create_app(db))
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200
    body = entry("r1", "s1", "scorer", 1, cost=0.25).model_dump(mode="json")
    assert client.post("/traces", json=body).json()["stored"] is True
    assert client.post("/traces", json=body).json()["stored"] is False
    assert client.get("/runs").json()[0]["run_id"] == "r1"
    assert client.get("/runs/r1/trace").json()["steps"][0]["agent"] == "scorer"
    assert "scorer" in client.get("/runs/r1/replay").text
    assert client.get("/runs/none/trace").status_code == 404
    assert (
        client.put("/runs/r1/budget", json={"limit_usd": 0.2}).json()["state"] == "needs_approval"
    )
    assert client.post("/runs/r1/budget/approve", json={"extra_usd": 1.0}).json()["state"] == "ok"
    assert client.post("/runs/zzz/budget/approve", json={"extra_usd": 1.0}).status_code == 404
    assert client.put("/registry/prompt/scorer", json={"content": "p1"}).json()["version"] == 1
    assert client.put("/registry/prompt/scorer", json={"content": "p2"}).json()["version"] == 2
    assert client.get("/registry/prompt/scorer").json()["version"] == 2
    assert client.get("/registry/prompt/scorer?version=1").json()["content"] == "p1"
    assert client.get("/registry/prompt/none").status_code == 404
    assert client.get("/registry/prompt").json() == ["scorer"]
    assert len(client.get("/registry/prompt/scorer/versions").json()) == 2
    items = [{"idea_id": "a", "expected": "GO", "predicted": "GO"}]
    assert client.post("/eval/confusion", json={"items": items}).json()["accuracy"] == 1.0
    bad = [{"idea_id": "a", "expected": "??", "predicted": "GO"}]
    assert client.post("/eval/confusion", json={"items": bad}).status_code == 422
    assert (
        client.post("/eval/compare", json={"before": items, "after": items}).json()[
            "accuracy_change"
        ]
        == 0
    )
    drift = client.post(
        "/drift", json={"baseline": {"s": {"a": 1}}, "current": {"s": {"a": 1}}}
    ).json()
    assert drift["overall"] == "stable"
    metrics = client.get("/metrics").json()
    assert metrics["totals"]["runs"] == 1
    page = client.get("/dashboard")
    assert page.status_code == 200
    assert "AgenticOps dashboard" in page.text
    assert "scorer" in page.text


def test_dashboard_escapes_html(db: Db) -> None:
    tracing.add_trace(db, entry("<script>alert(1)</script>", "s1", "<b>agent</b>", 1))
    page = TestClient(create_app(db)).get("/dashboard").text
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page


def test_concurrent_publishes_get_distinct_versions(db: Db) -> None:
    from concurrent.futures import ThreadPoolExecutor

    def publish(n: int) -> int:
        item, _ = registry.publish(db, "rubric", "risk", registry.RegistryIn(content=f"text {n}"))
        return item.version

    with ThreadPoolExecutor(max_workers=8) as pool:
        versions = list(pool.map(publish, range(8)))
    assert sorted(versions) == list(range(1, 9))
