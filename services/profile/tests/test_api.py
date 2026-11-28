from __future__ import annotations

from fastapi.testclient import TestClient

from tests.conftest import PROFILE, score, signup


def test_health_and_ready(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}
    r = client.get("/ready")
    assert r.status_code == 200 and r.json()["checks"]["database"] == "ok"


def test_ready_fails_when_database_is_down(client: TestClient) -> None:
    class BrokenSession:
        def execute(self, *_: object) -> None:
            raise RuntimeError("db down")

        def close(self) -> None:
            pass

    client.app.state.session_factory = BrokenSession  # type: ignore[attr-defined]
    r = client.get("/ready")
    assert r.status_code == 503 and r.json()["checks"]["database"] == "down"
    assert client.get("/health").status_code == 200  # liveness does not depend on the DB


def test_profile_versioning_over_http(client: TestClient, auth: dict[str, str]) -> None:
    assert client.get("/profile", headers=auth).status_code == 404
    first = client.put("/profile", json=PROFILE, headers=auth)
    assert first.status_code == 200 and first.json()["version"] == 1
    second = client.put("/profile", json={**PROFILE, "weekly_hours": 20}, headers=auth)
    assert second.json()["version"] == 2
    now = client.get("/profile", headers=auth).json()
    assert now["version"] == 2 and now["weekly_hours"] == 20
    old = client.get("/profile?version=1", headers=auth).json()
    assert old["weekly_hours"] == 10
    assert client.put("/profile", json={**PROFILE, "goal": "nope"}, headers=auth).status_code == 422
    assert client.put("/profile", json={**PROFILE, "extra": 1}, headers=auth).status_code == 422


def test_profiles_are_per_user(client: TestClient, auth: dict[str, str]) -> None:
    client.put("/profile", json=PROFILE, headers=auth)
    other = signup(client, "other@example.com")
    assert client.get("/profile", headers=other).status_code == 404


def test_ideas_versions_and_isolation(client: TestClient, auth: dict[str, str]) -> None:
    body = {"title": "Tutor", "description": "d", "target_user": "students"}
    created = client.post("/ideas", json=body, headers=auth)
    assert created.status_code == 201
    idea_id = created.json()["idea_id"]
    client.post("/ideas", json={**body, "idea_id": idea_id, "title": "Tutor 2"}, headers=auth)
    listing = client.get("/ideas", headers=auth).json()
    assert len(listing) == 1 and listing[0]["idea"]["title"] == "Tutor 2"
    versions = client.get(f"/ideas/{idea_id}/versions", headers=auth).json()
    assert [v["version"] for v in versions] == [1, 2]
    other = signup(client, "other@example.com")
    assert client.get(f"/ideas/{idea_id}/versions", headers=other).status_code == 404
    assert (
        client.post("/ideas", json={**body, "idea_id": idea_id}, headers=other).status_code == 409
    )
    assert client.get("/ideas", headers=other).json() == []


def test_idea_scores_need_evidence(client: TestClient, auth: dict[str, str]) -> None:
    body = {
        "title": "T",
        "description": "d",
        "target_user": "u",
        "scores": [score("demand", 4.0, evidence=False)],
    }
    assert client.post("/ideas", json=body, headers=auth).status_code == 422


def test_runs_history_and_compare(client: TestClient, auth: dict[str, str]) -> None:
    base = {"description": "d", "target_user": "u"}
    a = client.post(
        "/ideas", json={**base, "title": "A", "scores": [score("demand", 4.5)]}, headers=auth
    ).json()
    b = client.post(
        "/ideas", json={**base, "title": "B", "scores": [score("demand", 2.0)]}, headers=auth
    ).json()
    no_profile = client.post(
        "/runs",
        json={"mode": "validate", "idea_id": a["idea_id"], "rubric_version": "r1"},
        headers=auth,
    )
    assert no_profile.status_code == 409
    client.put("/profile", json=PROFILE, headers=auth)
    run = client.post(
        "/runs",
        json={"mode": "validate", "idea_id": a["idea_id"], "rubric_version": "r1"},
        headers=auth,
    )
    assert run.status_code == 201
    run_id = run.json()["run_id"]
    assert run.json()["profile_version"] == 1 and run.json()["status"] == "pending"
    client.patch(
        f"/runs/{run_id}",
        json={
            "status": "completed",
            "result": {
                "verdict": "PIVOT",
                "confidence": 0.5,
                "profile_version": 1,
                "rubric_version": "r1",
                "config_version": "c1",
                "score": 60.0,
            },
        },
        headers=auth,
    )
    got = client.get(f"/runs/{run_id}", headers=auth).json()
    assert got["verdict"] == "PIVOT" and got["status"] == "completed"
    hist = client.get("/history", headers=auth).json()
    assert hist[0]["idea_title"] == "A" and hist[0]["verdict"] == "PIVOT"
    assert client.get(f"/runs/{run_id}", headers=signup(client, "z@example.com")).status_code == 404
    assert (
        client.post(
            "/runs", json={"mode": "validate", "rubric_version": "r1"}, headers=auth
        ).status_code
        == 422
    )

    cmp = client.get(f"/compare?a={a['idea_id']}&b={b['idea_id']}", headers=auth).json()
    assert [r["dimension"] for r in cmp["dimensions"]] == [
        "demand",
        "competition",
        "differentiation",
        "feasibility",
        "risk",
        "learning",
    ]
    assert cmp["dimensions"][0]["delta"] == 2.5
    assert client.get(f"/compare?a={a['idea_id']}&b=missing", headers=auth).status_code == 404
