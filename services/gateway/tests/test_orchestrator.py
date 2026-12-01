"""The gateway against a fake M3 that follows the real orchestrator API (polling, approve)."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from gateway_service.orchestrator import HttpOrchestrator, NotSupportedError, RunNotFoundError
from gateway_service.upstream import UpstreamError

from .conftest import PROFILE, FakeServices, ScriptedOrchestrator, auth, build, read_events

STEP_INPUT = {
    "name": "input_rail",
    "status": "ok",
    "detail": "clean",
    "latency_ms": 5,
    "attempts": 1,
}
STEP_CACHE = {
    "name": "cache_lookup",
    "status": "ok",
    "detail": "miss",
    "latency_ms": 4,
    "attempts": 1,
}
STEP_BUDGET = {"name": "budget", "status": "waiting", "detail": "over budget", "latency_ms": 3}
STEP_VALID = {"name": "validators", "status": "ok", "detail": "6 scores", "latency_ms": 900}
VERDICT = {"verdict": {"verdict": "GO", "confidence": 0.7}, "scores": [], "from_cache": False}


class FakeM3:
    """Answers GET /runs/{id} from a script, one entry per poll (the last one repeats)."""

    def __init__(self, script: list[dict[str, Any]] | None = None) -> None:
        self.script = script or []
        self.polls = 0
        self.requests: list[tuple[str, str, Any]] = []
        self.start_status = 202

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.requests.append((request.method, request.url.path, body))
        path = request.url.path
        if request.method == "POST" and path in ("/runs/validate", "/runs/discover"):
            if self.start_status != 202:
                return httpx.Response(self.start_status, json={"detail": "idea is not valid"})
            return httpx.Response(202, json={"run_id": "run-abc123", "state": "created"})
        if request.method == "POST" and path.endswith("/approve"):
            return httpx.Response(200, json={"state": "validating"})
        if request.method == "GET" and path.startswith("/runs/"):
            if path != "/runs/run-abc123":
                return httpx.Response(404, json={"detail": "run not found"})
            entry = self.script[min(self.polls, len(self.script) - 1)]
            self.polls += 1
            return httpx.Response(200, json={"run_id": "run-abc123", "kind": "validate", **entry})
        return httpx.Response(404)


def orch(m3: FakeM3, **kw: Any) -> HttpOrchestrator:
    return HttpOrchestrator(
        "http://m3",
        "secret-secret-secret",
        transport=httpx.MockTransport(m3.handler),
        sleep=lambda _: None,
        **kw,
    )


IDEA = {"title": "T", "description": "D", "target_user": "U", "core_features": ["a"]}


def test_start_validate_builds_the_orchestrator_request() -> None:
    m3 = FakeM3()
    started = orch(m3).start(
        "validate",
        "u1",
        "tok",
        PROFILE,
        {"idea": IDEA, "objections": [{"dimension": "demand", "text": "x", "evidence_ids": []}]},
    )
    assert started["run_id"].startswith("run-abc123-") and started["status"] == "running"
    _, path, body = m3.requests[0]
    assert path == "/runs/validate"
    assert body["idea"]["idea_id"].startswith("idea-") and body["idea"]["title"] == "T"
    assert body["profile"] == PROFILE and body["objections"][0]["dimension"] == "demand"


def test_start_discover_renames_fields_and_caps_the_count() -> None:
    m3 = FakeM3()
    orch(m3).start("discover", "u1", "tok", PROFILE, {"niche_hint": "invoice", "max_ideas": 10})
    assert m3.requests[0][2] == {"profile": PROFILE, "niche": "invoice", "count": 10}
    orch(m3).start("discover", "u1", "tok", PROFILE, {"max_ideas": 3})
    assert m3.requests[1][2] == {"profile": PROFILE, "count": 3}


def test_run_ids_are_signed_per_user() -> None:
    o = orch(FakeM3())
    public = o.public_id("u1", "run-abc123")
    assert o.resolve(public, "u1") == "run-abc123"
    with pytest.raises(RunNotFoundError):
        o.resolve(public, "u2")  # another user
    with pytest.raises(RunNotFoundError):
        o.resolve("run-abc123-000000000000", "u1")  # forged tag
    with pytest.raises(RunNotFoundError):
        o.resolve("nodash", "u1")
    other = HttpOrchestrator("http://m3", "another-secret-value")
    with pytest.raises(RunNotFoundError):
        other.resolve(public, "u1")  # a different secret does not accept it


def test_events_follow_steps_approval_and_result() -> None:
    script: list[dict[str, Any]] = [
        {"state": "checking_cache", "steps": [STEP_INPUT, STEP_CACHE], "result": None},
        {
            "state": "awaiting_approval",
            "steps": [STEP_INPUT, STEP_CACHE, STEP_BUDGET],
            "result": {"needs_approval": True, "message": "needs $0.60 more"},
        },
        {
            "state": "awaiting_approval",
            "steps": [STEP_INPUT, STEP_CACHE, STEP_BUDGET],
            "result": {"needs_approval": True, "message": "needs $0.60 more"},
        },
        {"state": "validating", "steps": [STEP_INPUT, STEP_CACHE, STEP_BUDGET, STEP_VALID]},
        {
            "state": "done",
            "steps": [STEP_INPUT, STEP_CACHE, STEP_BUDGET, STEP_VALID],
            "result": VERDICT,
        },
    ]
    o = orch(FakeM3(script), approval_extra_usd=0.75)
    public = o.public_id("u1", "run-abc123")
    events = [e for e in o.events(public, "u1") if e]
    assert [e["type"] for e in events] == [
        "step",
        "step",
        "step",
        "approval_request",
        "step",
        "result",
        "done",
    ]
    assert [e["seq"] for e in events] == list(range(1, 8))
    assert events[0]["agent"] == "input_rail" and events[0]["data"]["detail"] == "clean"
    approval = events[3]["data"]
    assert approval["reason"] == "needs $0.60 more" and approval["extra_usd"] == 0.75
    assert events[5]["data"] == VERDICT


def test_failed_and_blocked_runs_end_with_the_reason() -> None:
    failed = orch(FakeM3([{"state": "failed", "steps": [], "error": "validators down"}]))
    events = [e for e in failed.events(failed.public_id("u1", "run-abc123"), "u1") if e]
    assert events[-1]["type"] == "error" and events[-1]["data"]["detail"] == "validators down"
    blocked = orch(
        FakeM3(
            [{"state": "blocked", "steps": [], "result": {"blocked": True, "reason": "injection"}}]
        )
    )
    events = [e for e in blocked.events(blocked.public_id("u1", "run-abc123"), "u1") if e]
    assert events[-1]["data"]["detail"] == "injection"


def test_a_quiet_run_sends_keepalives() -> None:
    clock = [0.0]
    m3 = FakeM3(
        [{"state": "validating", "steps": []}] * 3 + [{"state": "done", "steps": [], "result": {}}]
    )

    def tick(_: float) -> None:
        clock[0] += 10

    o = HttpOrchestrator(
        "http://m3",
        "s" * 20,
        transport=httpx.MockTransport(m3.handler),
        sleep=tick,
        clock=lambda: clock[0],
    )
    out = list(o.events(o.public_id("u1", "run-abc123"), "u1"))
    last = out[-1]
    assert None in out and last is not None and last["type"] == "done"


def test_get_maps_the_run_state() -> None:
    m3 = FakeM3([{"state": "awaiting_approval", "steps": [STEP_INPUT], "result": {"m": 1}}])
    o = orch(m3)
    run = o.get(o.public_id("u1", "run-abc123"), "u1")
    assert run["status"] == "waiting_approval" and run["state"] == "awaiting_approval"
    assert run["steps"] == [STEP_INPUT] and run["result"] == {"m": 1}


def test_approve_calls_m3_and_decline_does_not() -> None:
    m3 = FakeM3([{"state": "awaiting_approval", "steps": []}])
    o = orch(m3, approval_extra_usd=2.0)
    public = o.public_id("u1", "run-abc123")
    assert o.action(public, "u1", "approval", {"approve": True})["status"] == "approved"
    assert m3.requests[-1] == ("POST", "/runs/run-abc123/approve", {"extra_usd": 2.0})
    calls = len(m3.requests)
    assert o.action(public, "u1", "approval", {"approve": False})["status"] == "declined"
    assert len(m3.requests) == calls
    with pytest.raises(NotSupportedError):
        o.action(public, "u1", "answers", {"answers": {"a": "b"}})
    with pytest.raises(RunNotFoundError):
        o.action(public, "u2", "approval", {"approve": True})


def test_unknown_run_and_refused_start() -> None:
    m3 = FakeM3([{"state": "done", "steps": []}])
    o = orch(m3)
    with pytest.raises(RunNotFoundError):
        list(o.events(o.public_id("u1", "run-missing"), "u1"))
    m3.start_status = 422
    with pytest.raises(UpstreamError) as caught:
        o.start("validate", "u1", "tok", PROFILE, {"idea": IDEA})
    assert caught.value.status == 422 and "not valid" in caught.value.detail


# ---------- through the gateway app ----------


def gateway_with(m3: FakeM3, fake: FakeServices) -> TestClient:
    return build(fake, orchestrator=orch(m3))


def test_validate_end_to_end_through_the_gateway(fake: FakeServices) -> None:
    m3 = FakeM3(
        [
            {"state": "validating", "steps": [STEP_INPUT]},
            {"state": "done", "steps": [STEP_INPUT, STEP_VALID], "result": VERDICT},
        ]
    )
    client = gateway_with(m3, fake)
    started = client.post("/api/runs/validate", json={"idea": IDEA}, headers=auth())
    assert started.status_code == 202
    run_id = started.json()["run_id"]
    events = read_events(client, run_id, auth())
    assert [e["type"] for e in events] == ["step", "step", "result", "done"]
    assert events[2]["data"]["verdict"]["verdict"] == "GO"
    assert client.get(f"/api/runs/{run_id}", headers=auth()).json()["kind"] == "validate"


def test_other_users_cannot_follow_a_run(fake: FakeServices) -> None:
    m3 = FakeM3([{"state": "done", "steps": [], "result": {}}])
    client = gateway_with(m3, fake)
    run_id = client.post("/api/runs/validate", json={"idea": IDEA}, headers=auth()).json()["run_id"]
    assert client.get(f"/api/runs/{run_id}", headers=auth("u2")).status_code == 404
    assert client.get(f"/api/runs/{run_id}/events", headers=auth("u2")).status_code == 404
    assert (
        client.post(
            f"/api/runs/{run_id}/approval", json={"approve": True}, headers=auth("u2")
        ).status_code
        == 404
    )


def test_the_orchestrators_refusal_reaches_the_student(fake: FakeServices) -> None:
    m3 = FakeM3()
    m3.start_status = 422
    client = gateway_with(m3, fake)
    response = client.post("/api/runs/validate", json={"idea": IDEA}, headers=auth())
    assert response.status_code == 422 and "not valid" in response.json()["detail"]


def test_budget_options_are_validated_and_sent(fake: FakeServices) -> None:
    m3 = FakeM3()
    client = gateway_with(m3, fake)
    body = {"idea": IDEA, "budget_usd": 0.5, "estimated_cost_usd": 0.8}
    assert client.post("/api/runs/validate", json=body, headers=auth()).status_code == 202
    sent = m3.requests[0][2]
    assert sent["budget_usd"] == 0.5 and sent["estimated_cost_usd"] == 0.8
    for bad in ({"budget_usd": 0}, {"budget_usd": 1000}, {"estimated_cost_usd": -1}):
        response = client.post("/api/runs/validate", json={"idea": IDEA, **bad}, headers=auth())
        assert response.status_code == 422


def test_challenge_starts_a_new_run_with_the_objection(fake: FakeServices) -> None:
    m3 = FakeM3([{"state": "done", "steps": [], "result": VERDICT}])
    client = gateway_with(m3, fake)
    first = client.post(
        "/api/runs/validate", json={"idea": IDEA, "idea_id": "idea-7"}, headers=auth()
    )
    run_id = first.json()["run_id"]
    body = {
        "claim": "nobody asks for invoice reminders",
        "dimension": "demand",
        "evidence_ids": ["ev:hn:1"],
        "idea": IDEA,
        "idea_id": "idea-7",
    }
    response = client.post(f"/api/runs/{run_id}/challenge", json=body, headers=auth())
    assert response.status_code == 202 and response.json()["run_id"].startswith("run-abc123-")
    _, path, sent = m3.requests[-1]
    assert path == "/runs/validate"
    assert sent["idea"]["idea_id"] == "idea-7"
    assert sent["objections"] == [
        {
            "dimension": "demand",
            "text": "nobody asks for invoice reminders",
            "evidence_ids": ["ev:hn:1"],
        }
    ]


def test_challenge_is_validated_and_needs_ownership(fake: FakeServices) -> None:
    m3 = FakeM3([{"state": "done", "steps": [], "result": {}}])
    client = gateway_with(m3, fake)
    run_id = client.post("/api/runs/validate", json={"idea": IDEA}, headers=auth()).json()["run_id"]
    good = {"claim": "x", "dimension": "demand", "idea": IDEA}
    assert (
        client.post(f"/api/runs/{run_id}/challenge", json=good, headers=auth("u2")).status_code
        == 404
    )
    for bad in (
        {**good, "dimension": "luck"},
        {**good, "claim": ""},
        {k: v for k, v in good.items() if k != "idea"},
        {**good, "evidence_ids": ["e"] * 21},
        {k: v for k, v in good.items() if k != "dimension"},
    ):
        assert (
            client.post(f"/api/runs/{run_id}/challenge", json=bad, headers=auth()).status_code
            == 422
        )


def test_challenge_needs_the_orchestrator_in_direct_mode(client: TestClient) -> None:
    run_id = client.post("/api/runs/discover", json={}, headers=auth()).json()["run_id"]
    body = {"claim": "x", "dimension": "demand", "idea": IDEA}
    response = client.post(f"/api/runs/{run_id}/challenge", json=body, headers=auth())
    assert response.status_code == 501


def test_scripted_orchestrator_is_still_usable_for_discover(fake: FakeServices) -> None:
    client = build(fake, orchestrator=ScriptedOrchestrator())
    response = client.post(
        "/api/runs/discover", json={"max_ideas": 10, "budget_usd": 2}, headers=auth()
    )
    assert response.status_code == 202


SCORES = [
    {
        "dimension": "demand",
        "score": 4.0,
        "confidence": 0.8,
        "evidence_ids": ["ev:hn:1"],
        "abstained": False,
        "rubric_version": "v1",
        "rationale": "x",
    }
]
DONE_RESULT = {
    "verdict": {"verdict": "PIVOT", "score": 66.0, "confidence": 0.86, "rubric_version": "v1-abc"},
    "scores": SCORES,
    "from_cache": False,
}


def finished_run(fake: FakeServices) -> tuple[TestClient, str]:
    m3 = FakeM3([{"state": "done", "steps": [], "result": DONE_RESULT}])
    client = gateway_with(m3, fake)
    started = client.post(
        "/api/runs/validate", json={"idea": IDEA, "idea_id": "idea-7"}, headers=auth()
    )
    return client, started.json()["run_id"]


def test_record_saves_the_idea_with_its_scores_and_a_history_row(fake: FakeServices) -> None:
    client, run_id = finished_run(fake)
    response = client.post(
        f"/api/runs/{run_id}/record", json={"idea": IDEA, "idea_id": "idea-7"}, headers=auth()
    )
    assert response.status_code == 201
    assert response.json()["run"]["run_id"] == "m2-run-1"
    idea_post = next(
        b for (m, p), b in zip(fake.calls, fake.bodies, strict=True) if (m, p) == ("POST", "/ideas")
    )
    assert idea_post["idea_id"] == "idea-7"
    assert idea_post["scores"] == SCORES  # the scores come from M3, not from the client
    run_post = next(
        b for (m, p), b in zip(fake.calls, fake.bodies, strict=True) if (m, p) == ("POST", "/runs")
    )
    assert run_post["mode"] == "validate" and run_post["status"] == "completed"
    assert run_post["idea_id"] == "idea-7"
    assert run_post["result"]["verdict"] == "PIVOT"
    assert run_post["rubric_version"] == "v1-abc"


def test_record_refuses_client_supplied_scores_and_verdicts(fake: FakeServices) -> None:
    client, run_id = finished_run(fake)
    forged = {"idea": IDEA, "idea_id": "idea-7", "scores": SCORES, "verdict": {"verdict": "GO"}}
    assert client.post(f"/api/runs/{run_id}/record", json=forged, headers=auth()).status_code == 422


def test_record_needs_a_finished_validation_with_a_verdict(fake: FakeServices) -> None:
    running = gateway_with(FakeM3([{"state": "validating", "steps": []}]), fake)
    run_id = running.post("/api/runs/validate", json={"idea": IDEA}, headers=auth()).json()[
        "run_id"
    ]
    response = running.post(f"/api/runs/{run_id}/record", json={"idea": IDEA}, headers=auth())
    assert response.status_code == 409
    blocked = gateway_with(FakeM3([{"state": "done", "steps": [], "result": {}}]), fake)
    run_id = blocked.post("/api/runs/validate", json={"idea": IDEA}, headers=auth()).json()[
        "run_id"
    ]
    assert (
        blocked.post(f"/api/runs/{run_id}/record", json={"idea": IDEA}, headers=auth()).status_code
        == 409
    )
    assert ("POST", "/runs") not in fake.calls  # nothing is written for an unfinished run


def test_record_is_only_for_the_owner_and_needs_a_token(fake: FakeServices) -> None:
    client, run_id = finished_run(fake)
    other = client.post(f"/api/runs/{run_id}/record", json={"idea": IDEA}, headers=auth("u2"))
    assert other.status_code == 404
    assert client.post(f"/api/runs/{run_id}/record", json={"idea": IDEA}).status_code == 401
    assert ("POST", "/runs") not in fake.calls


def test_record_passes_on_a_refusal_from_m2(fake: FakeServices) -> None:
    client, run_id = finished_run(fake)
    fake.ideas_status = 422
    response = client.post(f"/api/runs/{run_id}/record", json={"idea": IDEA}, headers=auth())
    assert response.status_code == 422
    assert ("POST", "/runs") not in fake.calls  # no history row when the idea was refused
