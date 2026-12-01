from __future__ import annotations

import base64
import json
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from gateway_service.config import Settings
from gateway_service.main import create_app
from gateway_service.orchestrator import DirectDiscover, RunNotFoundError
from gateway_service.upstream import Upstream


def make_token(user: str = "u1") -> str:
    def part(data: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")

    return f"{part({'alg': 'HS256'})}.{part({'sub': user})}.sig"


TOKENS = {make_token("u1"): "u1", make_token("u2"): "u2"}
PROFILE = {
    "profile_id": "u1",
    "version": 2,
    "goal": "portfolio",
    "weekly_hours": 10,
    "weeks_available": 12,
    "skills": ["python"],
    "interests": ["invoice"],
    "compute": "laptop",
}
DISCOVER_RESULT = {
    "ideas": [{"idea": {"idea_id": "idea-1", "title": "A helper"}}],
    "dropped": [],
    "rounds_used": 2,
    "trace": [
        {"agent": "gap_analyst", "action": "select_gaps", "detail": "3 gaps"},
        {"agent": "skeptic", "action": "round_1", "detail": "2 objections"},
    ],
}


class FakeServices:
    """Stands in for M2 (profile) and M8 (ideation) behind httpx.MockTransport."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.bodies: list[Any] = []
        self.has_profile = True
        self.discover_status = 200
        self.down = False
        self.ideas_status = 201

    def _user(self, request: httpx.Request) -> str | None:
        header = request.headers.get("authorization", "")
        return TOKENS.get(header.removeprefix("Bearer ").strip())

    def profile_handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("refused")
        path = request.url.path
        self.calls.append((request.method, path))
        body = json.loads(request.content) if request.content else None
        self.bodies.append(body)
        if path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if path == "/auth/signup":
            return httpx.Response(201, json={"access_token": make_token("u1")})
        if path == "/auth/login":
            if body and body.get("password") == "correct-horse":
                return httpx.Response(200, json={"access_token": make_token("u1")})
            return httpx.Response(401, json={"detail": "wrong email or password"})
        user = self._user(request)
        if user is None:
            return httpx.Response(401, json={"detail": "bad token"})
        if path == "/history":
            return httpx.Response(200, json=[])
        if path == "/profile" and request.method == "GET":
            if not self.has_profile:
                return httpx.Response(404, json={"detail": "no profile"})
            return httpx.Response(200, json={**PROFILE, "profile_id": user})
        if path == "/profile":
            return httpx.Response(200, json={**PROFILE, **(body or {})})
        if path == "/compare":
            return httpx.Response(200, json={"a": request.url.params["a"]})
        if path == "/ideas" and request.method == "POST":
            if self.ideas_status != 201:
                return httpx.Response(self.ideas_status, json={"detail": "bad idea"})
            return httpx.Response(
                201, json={"idea_id": (body or {}).get("idea_id") or "idea-1", "version": 1}
            )
        if path == "/runs" and request.method == "POST":
            return httpx.Response(201, json={"run_id": "m2-run-1", "status": "completed"})
        return httpx.Response(200, json=[])

    def ideation_handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        self.calls.append((request.method, "ideation" + request.url.path))
        self.bodies.append(json.loads(request.content))
        if self.discover_status != 200:
            return httpx.Response(self.discover_status, json={"detail": "bad request"})
        return httpx.Response(200, json=DISCOVER_RESULT)


def settings(**over: Any) -> Settings:
    data: dict[str, Any] = {
        "profile_url": "http://profile",
        "ideation_url": "http://ideation",
        "rate_limit_per_minute": 1000,
        "auth_rate_limit_per_minute": 1000,
    }
    data.update(over)
    return Settings(**data)


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def build(
    fake: FakeServices, clock: Clock | None = None, orchestrator: Any = None, **over: Any
) -> TestClient:
    cfg = settings(**over)
    profile = Upstream(
        "profile",
        cfg.profile_url,
        client=httpx.Client(
            base_url=cfg.profile_url, transport=httpx.MockTransport(fake.profile_handler)
        ),
    )
    if orchestrator is None:
        ideation = Upstream(
            "ideation",
            "http://ideation",
            client=httpx.Client(
                base_url="http://ideation", transport=httpx.MockTransport(fake.ideation_handler)
            ),
        )
        orchestrator = DirectDiscover(ideation, 5)
    app = create_app(cfg, profile=profile, orchestrator=orchestrator, clock=clock or Clock())
    return TestClient(app)


def auth(user: str = "u1") -> dict[str, str]:
    return {"Authorization": f"Bearer {make_token(user)}"}


def read_events(client: TestClient, run_id: str, headers: dict[str, str]) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    with client.stream("GET", f"/api/runs/{run_id}/events", headers=headers) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        for line in response.iter_lines():
            if line.startswith("data:"):
                events.append(json.loads(line[5:]))
    return events


@pytest.fixture()
def fake() -> FakeServices:
    return FakeServices()


@pytest.fixture()
def client(fake: FakeServices) -> TestClient:
    return build(fake)


class ScriptedOrchestrator:
    """An orchestrator double for the mode where M3 owns the runs."""

    def __init__(self, events: list[dict[str, Any] | None] | None = None) -> None:
        self.started: list[tuple[str, str, dict[str, Any], dict[str, Any]]] = []
        self.actions: list[tuple[str, str, dict[str, Any]]] = []
        self.script = events if events is not None else []

    def start(
        self, kind: str, user_id: str, token: str, profile: dict[str, Any], payload: dict[str, Any]
    ) -> dict[str, Any]:
        self.started.append((kind, user_id, profile, payload))
        return {"run_id": "run_1", "status": "running"}

    def get(self, run_id: str, user_id: str) -> dict[str, Any]:
        if run_id != "run_1":
            raise RunNotFoundError()
        return {"run_id": run_id, "status": "running"}

    def events(self, run_id: str, user_id: str) -> Iterator[dict[str, Any] | None]:
        yield from self.script

    def action(self, run_id: str, user_id: str, name: str, body: dict[str, Any]) -> dict[str, Any]:
        self.actions.append((name, user_id, body))
        return {"ok": True, "action": name}


EventsFactory = Callable[[], ScriptedOrchestrator]
