from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx
import pytest
from fastapi.testclient import TestClient
from idea_schemas import Dimension, Evidence, Goal, Idea, Profile

from scorer_service.backends import (
    BackendError,
    GeminiBackend,
    OpenAICompatBackend,
    ToolsProxyBackend,
    parse_json_object,
)
from scorer_service.main import create_app
from scorer_service.scoring import ScoreRequest, score

NOW = datetime(2026, 11, 28, tzinfo=UTC)


class Fake:
    """A backend that returns canned replies in order and counts its calls."""

    def __init__(self, *replies: str | Exception, name: str = "local", up: bool = True) -> None:
        self.replies = list(replies)
        self.calls = 0
        self.name = name
        self.up = up
        self.seen: list[list[dict[str, str]]] = []

    def complete(self, messages: list[dict[str, str]]) -> str:
        self.calls += 1
        self.seen.append(messages)
        reply = self.replies.pop(0) if self.replies else "{}"
        if isinstance(reply, Exception):
            raise reply
        return reply

    def ping(self) -> bool:
        return self.up


def evidence(n: int) -> list[Evidence]:
    return [
        Evidence(
            evidence_id=f"ev:hackernews:{i}",
            card_id=f"hackernews:{i}",
            source="hackernews",
            platform="hn",
            url="https://example.com",
            snippet=f"people complain about invoices {i}",
            retrieved_at=NOW,
        )
        for i in range(1, n + 1)
    ]


def request(n_evidence: int = 3, dimension: Dimension = Dimension.DEMAND) -> ScoreRequest:
    return ScoreRequest(
        dimension=dimension,
        idea=Idea(
            idea_id="i1",
            title="Invoice reminder bot",
            description="Sends reminders.",
            target_user="freelancers",
            core_features=["reminders", "templates"],
            estimated_hours=30,
        ),
        profile=Profile(
            profile_id="p1",
            version=1,
            goal=Goal.PORTFOLIO,
            weekly_hours=10,
            weeks_available=6,
            skills=["python"],
            interests=["docker"],
        ),
        evidence=evidence(n_evidence),
    )


GOOD = json.dumps(
    {"score": 3.5, "confidence": 0.7, "evidence_ids": ["E1", "E3"], "rationale": "ok"}
)


def test_good_reply_maps_refs_back_to_real_evidence_ids() -> None:
    local = Fake(GOOD)
    out = score(request(), local)
    assert out.served_by == "local"
    assert out.score.score == 3.5
    assert out.score.evidence_ids == ["ev:hackernews:1", "ev:hackernews:3"]
    assert out.score.abstained is False
    assert local.calls == 1


def test_prompt_uses_short_refs_not_long_ids() -> None:
    local = Fake(GOOD)
    score(request(), local)
    user = local.seen[0][1]["content"]
    assert "[E1]" in user
    assert "ev:hackernews" not in user
    assert "Score the dimension demand." in user


def test_no_evidence_abstains_without_calling_the_model() -> None:
    local = Fake(GOOD)
    out = score(request(n_evidence=0), local)
    assert out.score.abstained is True
    assert out.score.score is None
    assert out.served_by == "none"
    assert local.calls == 0


def test_invalid_reply_is_retried_then_succeeds() -> None:
    local = Fake("not json", GOOD)
    out = score(request(), local)
    assert out.score.score == 3.5
    assert out.attempts == 2


def test_invented_evidence_ref_is_rejected() -> None:
    bad = json.dumps({"score": 4, "confidence": 0.9, "evidence_ids": ["E99"], "rationale": "x"})
    out = score(request(), Fake(bad, bad))
    assert out.score.abstained is True
    assert out.served_by == "none"


def test_falls_back_to_hosted_when_local_keeps_failing() -> None:
    local = Fake("junk", "junk")
    hosted = Fake(GOOD, name="hosted")
    out = score(request(), local, hosted)
    assert out.served_by == "hosted"
    assert out.score.score == 3.5
    assert out.attempts == 3
    assert out.cost_usd > 0  # hosted calls carry a shadow price so budgets see real spend


def test_backend_exception_is_handled() -> None:
    local = Fake(BackendError("down"), BackendError("down"))
    out = score(request(), local)
    assert out.score.abstained is True


def test_model_may_abstain() -> None:
    reply = json.dumps({"abstain": True, "rationale": "evidence is off topic"})
    out = score(request(), Fake(reply))
    assert out.score.abstained is True
    assert out.score.rationale == "evidence is off topic"
    assert out.served_by == "local"


def test_only_first_eight_evidence_items_are_used() -> None:
    local = Fake(GOOD)
    score(request(n_evidence=12), local)
    user = local.seen[0][1]["content"]
    assert "[E8]" in user
    assert "[E9]" not in user


def test_parse_json_object() -> None:
    assert parse_json_object('```json\n{"a": 1}\n```') == {"a": 1}
    with pytest.raises(BackendError):
        parse_json_object("[1, 2]")
    with pytest.raises(BackendError):
        parse_json_object("nope")


def test_openai_compatible_backend_request_and_reply() -> None:
    seen: dict[str, object] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"] = str(req.url)
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": GOOD}}]})

    backend = OpenAICompatBackend(
        "http://model:8080", "scorer", client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    assert backend.complete([{"role": "user", "content": "hi"}]) == GOOD
    assert seen["url"] == "http://model:8080/v1/chat/completions"
    assert seen["body"]["temperature"] == 0.0  # type: ignore[index]
    failing = OpenAICompatBackend(
        "http://m",
        "s",
        client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500))),
    )
    with pytest.raises(BackendError):
        failing.complete([{"role": "user", "content": "hi"}])


def test_hosted_backend_rotates_keys_on_quota_error() -> None:
    used: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        key = req.headers["x-goog-api-key"]
        used.append(key)
        if key == "k1":
            return httpx.Response(429, json={})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": GOOD}]}}]})

    backend = GeminiBackend(
        ["k1", "k2"], "m", client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    assert (
        backend.complete([{"role": "system", "content": "s"}, {"role": "user", "content": "u"}])
        == GOOD
    )
    assert used == ["k1", "k2"]
    with pytest.raises(BackendError):
        GeminiBackend([], "m")


def test_api_endpoints() -> None:
    app = create_app(Fake(GOOD), None)
    client = TestClient(app)
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200
    body = request().model_dump(mode="json")
    resp = client.post("/score", json=body)
    assert resp.status_code == 200
    assert resp.json()["score"]["score"] == 3.5
    assert client.post("/score", json={"dimension": "demand"}).status_code == 422
    down = TestClient(create_app(Fake(up=False), None))
    assert down.get("/ready").status_code == 503
    with_fallback = TestClient(create_app(Fake(up=False), Fake(name="hosted")))
    assert with_fallback.get("/ready").status_code == 200


def test_local_calls_cost_nothing() -> None:
    out = score(request(), Fake(GOOD))
    assert out.served_by == "local"
    assert out.cost_usd == 0.0


def test_deadline_stops_further_attempts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCORE_DEADLINE_S", "-1")
    local = Fake("junk", "junk")
    hosted = Fake(GOOD, name="hosted")
    out = score(request(), local, hosted)
    assert out.score.abstained is True
    assert out.attempts == 1


def test_tools_proxy_backend_returns_the_text_and_maps_errors() -> None:
    def ok(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        assert body["json"] is True and req.url.path == "/llm/chat"
        return httpx.Response(200, json={"text": GOOD, "model": "m", "cost_usd": 0.0})

    backend = ToolsProxyBackend("http://tools:8000", httpx.Client(transport=httpx.MockTransport(ok)))
    assert backend.complete([{"role": "user", "content": "u"}]) == GOOD

    bad = ToolsProxyBackend(
        "http://tools:8000",
        httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(502, json={}))),
    )
    with pytest.raises(BackendError):
        bad.complete([{"role": "user", "content": "u"}])
