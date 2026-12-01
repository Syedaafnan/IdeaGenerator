from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from ideation_service.clients import DependencyError, GapsResult
from ideation_service.textutil import (
    first_sentence,
    keywords,
    kind_of,
    likely_role,
    overlap,
    problem_phrase,
    risk_sentence,
)

from .conftest import FakeCritic, FakeGaps, FakeKb, competitors, make_client, profile


def body(**over: object) -> dict[str, object]:
    data: dict[str, object] = {"profile": profile().model_dump(mode="json")}
    data.update(over)
    return data


def test_problem_phrase_strips_openers() -> None:
    assert problem_phrase("Ask HN: how do I send invoice reminders?") == "send invoice reminders"
    assert (
        problem_phrase("Is there a tool to track unpaid client bills")
        == "track unpaid client bills"
    )
    assert problem_phrase("How to handle late payment") == "handle late payment"
    assert problem_phrase("Show HN: Acme invoicing") == "Acme invoicing"
    assert len(problem_phrase("x" * 300)) <= 90


def test_keywords_and_overlap() -> None:
    assert keywords("How do I send invoice reminders to freelancers") == [
        "send",
        "invoice",
        "reminders",
        "freelancers",
    ]
    assert overlap(["invoice", "reminders"], "An invoice tool") == 0.5
    assert overlap([], "anything") == 0.0


def test_roles_risk_and_kinds() -> None:
    assert likely_role(["a freelancer asks", "another freelancer", "a developer"]) == "freelancers"
    assert likely_role(["nothing special"]) is None
    assert risk_sentence("We worry about GDPR") == "We worry about GDPR"
    assert risk_sentence("Nice colours") is None
    assert kind_of("github", "repo") == "launch"
    assert kind_of("hackernews", "Show HN: thing") == "launch"
    assert kind_of("hackernews", "Ask HN: thing") == "mention"
    assert first_sentence("Title here. Body text. More") == "Title here"


def test_health_ready_and_config() -> None:
    client = make_client()
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json() == {"status": "ready"}
    assert client.get("/config").json()["max_rounds"] == 3


@pytest.mark.parametrize("down", ["gaps", "kb", "critic"])
def test_not_ready_when_a_dependency_is_down(down: str) -> None:
    client = make_client(
        FakeGaps(up=down != "gaps"), FakeKb(up=down != "kb"), FakeCritic(up=down != "critic")
    )
    response = client.get("/ready")
    assert response.status_code == 503


def test_discover_returns_ideas_with_evidence() -> None:
    client = make_client(kb=FakeKb(competitors(3)))
    data = client.post("/discover", json=body()).json()
    assert data["ranked"] and data["rounds_used"] == 3
    assert [i["idea_id"] for i in data["ideas"]] == [r["idea"]["idea_id"] for r in data["ranked"]]
    first = data["ranked"][0]
    assert first["gap_evidence_ids"] and first["debate"] and first["evidence"]
    assert data["trace"]


def test_discover_validates_the_request() -> None:
    client = make_client()
    assert client.post("/discover", json=body(rounds=4)).status_code == 422
    assert client.post("/discover", json=body(max_ideas=0)).status_code == 422
    assert client.post("/discover", json={}).status_code == 422
    bad = profile().model_dump(mode="json") | {"weekly_hours": 0}
    assert client.post("/discover", json=body(profile=bad)).status_code == 422


def test_dependency_failure_is_a_502_not_made_up_ideas() -> None:
    class Broken(FakeGaps):
        def gaps(self, limit: int) -> GapsResult:
            raise DependencyError("analyst", "GET /gaps failed: connection refused")

    response = make_client(gaps=Broken()).post("/discover", json=body())
    assert response.status_code == 502
    assert "analyst" in response.json()["detail"]


def test_missing_service_urls_stop_the_start(monkeypatch: pytest.MonkeyPatch) -> None:
    from ideation_service.main import create_app

    for name in ("ANALYST_URL", "KB_URL", "CRITIC_URL"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(RuntimeError, match="ANALYST_URL"):
        create_app()


def test_client_type_is_testclient() -> None:
    assert isinstance(make_client(), TestClient)
