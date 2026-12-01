from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from gateway_service.config import Settings
from gateway_service.main import _bearer, _sub
from gateway_service.metrics import Metrics
from gateway_service.orchestrator import NotSupportedError, RunNotFoundError
from gateway_service.ratelimit import RateLimiter

from .conftest import (
    DISCOVER_RESULT,
    PROFILE,
    Clock,
    FakeServices,
    ScriptedOrchestrator,
    auth,
    build,
    make_token,
    read_events,
)

# ---------- basics ----------


def test_health_ready_and_public_config(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json() == {"status": "ready"}
    config = client.get("/api/config").json()
    assert config["mode"] == "direct" and config["validate_available"] is False


def test_not_ready_when_profile_is_down(fake: FakeServices) -> None:
    fake.down = True
    assert build(fake).get("/ready").status_code == 503


# ---------- auth and validation ----------


def test_signup_and_login_are_passed_through(client: TestClient) -> None:
    ok = client.post("/api/auth/signup", json={"email": "A@Ex.com", "password": "longenough1"})
    assert ok.status_code == 201 and "access_token" in ok.json()
    good = client.post("/api/auth/login", json={"email": "a@ex.com", "password": "correct-horse"})
    assert good.status_code == 200
    bad = client.post("/api/auth/login", json={"email": "a@ex.com", "password": "nope"})
    assert bad.status_code == 401 and bad.json()["detail"] == "wrong email or password"


def test_signup_is_validated_at_the_edge(client: TestClient, fake: FakeServices) -> None:
    for body in (
        {"email": "not-an-email", "password": "longenough1"},
        {"email": "a@ex.com", "password": "short"},
        {"email": "a@ex.com", "password": "longenough1", "admin": True},
        {},
    ):
        assert client.post("/api/auth/signup", json=body).status_code == 422
    assert fake.calls == []  # nothing invalid reached M2


def test_email_is_lowercased_before_forwarding(client: TestClient, fake: FakeServices) -> None:
    client.post("/api/auth/login", json={"email": "  A@Ex.COM ", "password": "x"})
    assert fake.bodies[-1]["email"] == "a@ex.com"


def test_protected_routes_need_a_valid_token(client: TestClient) -> None:
    assert client.get("/api/profile").status_code == 401
    assert client.get("/api/profile", headers={"Authorization": "Basic abc"}).status_code == 401
    assert client.get("/api/profile", headers=auth("nobody")).status_code == 401
    assert client.get("/api/profile", headers=auth()).status_code == 200


def test_token_check_is_cached_then_expires(fake: FakeServices) -> None:
    clock = Clock()
    client = build(fake, clock=clock, token_cache_seconds=30)
    for _ in range(3):
        client.get("/api/ideas", headers=auth())
    assert fake.calls.count(("GET", "/history")) == 1
    clock.now += 31
    client.get("/api/ideas", headers=auth())
    assert fake.calls.count(("GET", "/history")) == 2


def test_profile_update_is_validated_and_forwarded(client: TestClient, fake: FakeServices) -> None:
    good = {"goal": "startup", "weekly_hours": 8, "weeks_available": 10, "skills": ["go"]}
    ok = client.put("/api/profile", json=good, headers=auth())
    assert ok.status_code == 200 and ok.json()["goal"] == "startup"
    assert fake.bodies[-1] == {**good, "compute": "laptop", "interests": []}
    for bad in (
        {**good, "weekly_hours": 0},
        {**good, "weekly_hours": 500},
        {**good, "goal": "world domination"},
        {**good, "skills": ["x"] * 31},
        {**good, "profile_id": "someone-else"},
    ):
        assert client.put("/api/profile", json=bad, headers=auth()).status_code == 422


def test_ideas_history_and_compare(client: TestClient) -> None:
    assert client.get("/api/ideas", headers=auth()).status_code == 200
    idea = {"title": "T", "description": "D", "target_user": "U", "core_features": ["a"]}
    assert client.post("/api/ideas", json=idea, headers=auth()).status_code == 201
    assert client.post("/api/ideas", json={"title": ""}, headers=auth()).status_code == 422
    assert client.get("/api/ideas/idea-1/versions", headers=auth()).status_code == 200
    assert client.get("/api/ideas/bad id/versions", headers=auth()).status_code == 422
    assert client.get("/api/history?limit=5&offset=0", headers=auth()).status_code == 200
    assert client.get("/api/history?limit=0", headers=auth()).status_code == 422
    assert client.get("/api/history?limit=500", headers=auth()).status_code == 422
    assert client.get("/api/compare?a=x&b=y", headers=auth()).json() == {"a": "x"}
    assert client.get("/api/compare?a=x", headers=auth()).status_code == 422
    assert client.get("/api/compare?a=x&b=bad:id", headers=auth()).status_code == 422


# ---------- rate limits, size, metrics, upstream errors ----------


def test_rate_limit_per_user_and_reset(fake: FakeServices) -> None:
    clock = Clock()
    client = build(fake, clock=clock, rate_limit_per_minute=3)
    codes = [client.get("/api/ideas", headers=auth()).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    refused = client.get("/api/ideas", headers=auth())
    assert refused.status_code == 429 and int(refused.headers["Retry-After"]) >= 1
    assert client.get("/api/ideas", headers=auth("u2")).status_code == 200  # another user
    clock.now += 61
    assert client.get("/api/ideas", headers=auth()).status_code == 200


def test_login_attempts_have_their_own_stricter_limit(fake: FakeServices) -> None:
    client = build(fake, auth_rate_limit_per_minute=2)
    body = {"email": "a@ex.com", "password": "wrong"}
    codes = [client.post("/api/auth/login", json=body).status_code for _ in range(3)]
    assert codes == [401, 401, 429]


def test_health_and_metrics_are_never_rate_limited(fake: FakeServices) -> None:
    client = build(fake, rate_limit_per_minute=1)
    assert all(client.get("/health").status_code == 200 for _ in range(5))
    assert all(client.get("/metrics").status_code == 200 for _ in range(5))


def test_oversized_body_is_refused(fake: FakeServices) -> None:
    client = build(fake, max_body_bytes=200)
    big = {"email": "a@ex.com", "password": "x" * 400}
    assert client.post("/api/auth/login", json=big).status_code == 413


def test_metrics_text(fake: FakeServices) -> None:
    client = build(fake, rate_limit_per_minute=1)
    client.get("/api/ideas", headers=auth())
    client.get("/api/ideas", headers=auth())
    text = client.get("/metrics").text
    assert 'gateway_requests_total{method="GET",route="/api/ideas",status="200"} 1' in text
    assert "gateway_rate_limited_total" in text and 'scope="user"' in text
    assert "gateway_request_seconds_count" in text and "gateway_requests_in_flight" in text


def test_a_failing_service_is_a_502_without_internal_details(fake: FakeServices) -> None:
    client = build(fake)
    fake.down = True
    response = client.post("/api/auth/login", json={"email": "a@ex.com", "password": "x"})
    assert response.status_code == 502
    assert response.json() == {"detail": "profile service unavailable"}
    assert "refused" not in response.text


def test_request_id_is_returned_and_kept(client: TestClient) -> None:
    assert len(client.get("/health").headers["x-request-id"]) >= 8
    kept = client.get("/health", headers={"X-Request-ID": "abc123"})
    assert kept.headers["x-request-id"] == "abc123"


# ---------- runs in direct mode ----------


def test_discover_streams_progress_then_result(client: TestClient, fake: FakeServices) -> None:
    started = client.post("/api/runs/discover", json={"niche_hint": "invoice"}, headers=auth())
    assert started.status_code == 202
    run_id = started.json()["run_id"]
    events = read_events(client, run_id, auth())
    assert [e["type"] for e in events] == ["step", "step", "step", "result", "done"]
    assert events[-1]["data"]["ideas"] == 1
    assert events[3]["data"]["rounds_used"] == DISCOVER_RESULT["rounds_used"]
    sent = next(b for b in fake.bodies if isinstance(b, dict) and "profile" in b)
    assert sent["profile"]["profile_id"] == "u1" and sent["niche_hint"] == "invoice"
    assert sent["rounds"] == 3
    state = client.get(f"/api/runs/{run_id}", headers=auth()).json()
    assert state["status"] == "done" and state["result"]["ideas"]


def test_discover_needs_a_saved_profile(client: TestClient, fake: FakeServices) -> None:
    fake.has_profile = False
    response = client.post("/api/runs/discover", json={}, headers=auth())
    assert response.status_code == 409


def test_discover_input_is_validated(client: TestClient) -> None:
    assert (
        client.post("/api/runs/discover", json={"max_ideas": 99}, headers=auth()).status_code == 422
    )
    assert client.post("/api/runs/discover", json={"x": 1}, headers=auth()).status_code == 422
    assert client.post("/api/runs/discover", json={}).status_code == 401


def test_runs_belong_to_their_owner(client: TestClient) -> None:
    run_id = client.post("/api/runs/discover", json={}, headers=auth()).json()["run_id"]
    assert client.get(f"/api/runs/{run_id}", headers=auth("u2")).status_code == 404
    assert client.get(f"/api/runs/{run_id}/events", headers=auth("u2")).status_code == 404
    assert client.get("/api/runs/unknown", headers=auth()).status_code == 404
    assert client.get("/api/runs/bad id", headers=auth()).status_code == 422


def test_failed_discover_ends_with_an_error_event(client: TestClient, fake: FakeServices) -> None:
    fake.discover_status = 422
    run_id = client.post("/api/runs/discover", json={}, headers=auth()).json()["run_id"]
    events = read_events(client, run_id, auth())
    assert events[-1]["type"] == "error"
    assert client.get(f"/api/runs/{run_id}", headers=auth()).json()["status"] == "failed"


def test_validate_and_actions_need_the_orchestrator(client: TestClient) -> None:
    idea = {"title": "T", "description": "D", "target_user": "U"}
    response = client.post("/api/runs/validate", json={"idea": idea}, headers=auth())
    assert response.status_code == 501 and "orchestrator" in response.json()["detail"]
    run_id = client.post("/api/runs/discover", json={}, headers=auth()).json()["run_id"]
    approval = client.post(f"/api/runs/{run_id}/approval", json={"approve": True}, headers=auth())
    assert approval.status_code == 501
    assert client.get("/api/config").json()["validate_available"] is False


# ---------- runs when M3 owns them ----------


def make_orchestrated(
    fake: FakeServices, script: list[dict[str, Any] | None] | None = None
) -> tuple[TestClient, ScriptedOrchestrator]:
    orchestrator = ScriptedOrchestrator(script)
    client = build(fake, orchestrator=orchestrator)
    return client, orchestrator


def test_validate_goes_to_the_orchestrator_with_user_and_profile(fake: FakeServices) -> None:
    client, orchestrator = make_orchestrated(fake)
    idea = {"title": "T", "description": "D", "target_user": "U", "core_features": ["a"]}
    response = client.post(
        "/api/runs/validate", json={"idea": idea, "idea_id": "idea-9"}, headers=auth()
    )
    assert response.status_code == 202 and response.json()["run_id"] == "run_1"
    kind, user_id, profile, payload = orchestrator.started[0]
    assert (kind, user_id) == ("validate", "u1")
    assert profile == {**PROFILE, "profile_id": "u1"}
    assert payload["idea"]["title"] == "T" and payload["idea_id"] == "idea-9"
    assert (
        client.post("/api/runs/validate", json={"idea": {"title": "x"}}, headers=auth()).status_code
        == 422
    )


def test_actions_are_validated_and_forwarded(fake: FakeServices) -> None:
    client, orchestrator = make_orchestrated(fake)
    ok = [
        client.post("/api/runs/run_1/approval", json={"approve": False}, headers=auth()),
        client.post("/api/runs/run_1/answers", json={"answers": {"hours": "40"}}, headers=auth()),
        client.post(
            "/api/runs/run_1/whatif", json={"change_index": 1, "apply": True}, headers=auth()
        ),
    ]
    assert all(r.status_code == 200 for r in ok)
    assert [a[0] for a in orchestrator.actions] == ["approval", "answers", "whatif"]
    assert orchestrator.actions[2][2] == {"change_index": 1, "apply": True}
    bad = [
        client.post("/api/runs/run_1/approval", json={}, headers=auth()),
        client.post("/api/runs/run_1/answers", json={"answers": {}}, headers=auth()),
        client.post("/api/runs/run_1/whatif", json={"change_index": -1}, headers=auth()),
    ]
    assert all(r.status_code == 422 for r in bad)
    assert len(orchestrator.actions) == 3


def test_events_are_relayed_as_server_sent_events(fake: FakeServices) -> None:
    script: list[dict[str, Any] | None] = [
        {"seq": 1, "type": "step", "agent": "scorer", "data": {"detail": "demand"}},
        None,
        {"seq": 2, "type": "approval_request", "agent": None, "data": {"cost": 0.4}},
        {"seq": 3, "type": "done", "agent": None, "data": {}},
    ]
    client, _ = make_orchestrated(fake, script)
    with client.stream("GET", "/api/runs/run_1/events", headers=auth()) as response:
        text = "".join(response.iter_text())
    assert "event: step\n" in text and "event: approval_request\n" in text
    assert "id: 2\n" in text and ": keepalive" in text
    assert response.headers["cache-control"] == "no-cache"


def test_a_lost_stream_ends_with_an_error_event(fake: FakeServices) -> None:
    class Broken(ScriptedOrchestrator):
        def events(self, run_id: str, user_id: str) -> Any:
            yield {"seq": 1, "type": "step", "agent": None, "data": {}}
            raise RunNotFoundError()

    client = build(fake, orchestrator=Broken())
    with client.stream("GET", "/api/runs/run_1/events", headers=auth()) as response:
        text = "".join(response.iter_text())
    assert "event: error" in text and "progress stream lost" in text
    assert "gateway_stream_errors_total 1" in client.get("/metrics").text


def test_unknown_run_is_a_404_before_streaming(fake: FakeServices) -> None:
    client, _ = make_orchestrated(fake)
    assert client.get("/api/runs/run_2/events", headers=auth()).status_code == 404


def test_orchestrator_mode_reports_validate_available() -> None:
    settings = Settings(profile_url="http://p", orchestrator_url="http://o")
    assert settings.mode == "orchestrator"


# ---------- units ----------


def test_rate_limiter_window_and_prune() -> None:
    now = [0.0]
    limiter = RateLimiter(2, window=10, clock=lambda: now[0])
    assert limiter.check("a") == (True, 0) and limiter.check("a") == (True, 0)
    allowed, wait = limiter.check("a")
    assert not allowed and 1 <= wait <= 11
    assert limiter.check("b")[0]
    now[0] = 11
    assert limiter.check("a")[0]


def test_metrics_render_has_help_lines() -> None:
    metrics = Metrics()
    metrics.observe("GET", "/x", 200, 0.5)
    metrics.inc("gateway_runs_started", kind="discover")
    text = metrics.render()
    assert "# TYPE gateway_requests_total counter" in text
    assert 'gateway_runs_started_total{kind="discover"} 1' in text


def test_token_helpers() -> None:
    assert _sub(make_token("u9")) == "u9"
    assert _sub("garbage") is None
    assert _sub("a.bm90anNvbg.c") is None


def test_bearer_parsing() -> None:
    class Req:
        def __init__(self, value: str) -> None:
            self.headers = {"authorization": value}

    assert _bearer(Req("Bearer abc")) == "abc"  # type: ignore[arg-type]
    assert _bearer(Req("bearer  abc ")) == "abc"  # type: ignore[arg-type]
    assert _bearer(Req("Token abc")) is None  # type: ignore[arg-type]
    assert _bearer(Req("Bearer ")) is None  # type: ignore[arg-type]


def test_settings_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("PROFILE_URL", "IDEATION_URL", "ORCHESTRATOR_URL", "CORS_ORIGINS"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(RuntimeError, match="PROFILE_URL"):
        Settings.from_env()
    monkeypatch.setenv("PROFILE_URL", "http://profile:8000")
    monkeypatch.setenv("IDEATION_URL", "http://ideation:8000")
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "30")
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:5173, https://app.example")
    settings = Settings.from_env()
    assert settings.rate_limit_per_minute == 30 and settings.mode == "direct"
    assert settings.cors_origins == ["http://localhost:5173", "https://app.example"]


def test_missing_both_backends_stops_the_start() -> None:
    from gateway_service.main import create_app

    with pytest.raises(RuntimeError, match="IDEATION_URL or ORCHESTRATOR_URL"):
        create_app(Settings(profile_url="http://p"))


def test_not_supported_error_is_a_plain_exception() -> None:
    assert issubclass(NotSupportedError, Exception)
