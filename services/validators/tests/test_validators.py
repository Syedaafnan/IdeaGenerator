from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from idea_schemas import Dimension, Evidence, Goal, Idea, Profile

from validators_service.agents import AGENTS, ValidateRequest, validate
from validators_service.clients import KBClient, ScorerClient, TraceClient
from validators_service.facts import duplicate_product, gate_facts, risk_blockers, similarity
from validators_service.main import create_app

NOW = datetime(2026, 11, 28, tzinfo=UTC)


def idea(title: str = "Invoice reminder bot", features: list[str] | None = None) -> Idea:
    return Idea(
        idea_id="i1",
        title=title,
        description="Sends polite reminders about unpaid invoices.",
        target_user="freelancers",
        core_features=features or ["reminders", "templates"],
        estimated_hours=30,
    )


def profile() -> Profile:
    return Profile(
        profile_id="p1", version=1, goal=Goal.PORTFOLIO, weekly_hours=10, weeks_available=6
    )


def hit(n: int, platform: str = "hn", title: str | None = None) -> dict[str, Any]:
    source = {"hn": "hackernews", "github": "github"}[platform]
    ev = Evidence(
        evidence_id=f"ev:{source}:{n}",
        card_id=f"{source}:{n}",
        source=source,
        platform=platform,
        url="https://example.com",
        snippet="snippet text",
        retrieved_at=NOW,
    )
    return {
        "card_id": ev.card_id,
        "title": title or f"title {n}",
        "snippet": "snippet text",
        "platform": platform,
        "evidence": ev.model_dump(mode="json"),
    }


def score_json(dimension: str, value: float = 3.0) -> dict[str, Any]:
    return {
        "score": {
            "dimension": dimension,
            "score": value,
            "confidence": 0.7,
            "evidence_ids": ["ev:hackernews:1"],
            "abstained": False,
            "rubric_version": "v1",
            "rationale": "ok",
        },
        "served_by": "local",
        "cost_usd": 0.001,
        "attempts": 1,
        "latency_ms": 5,
    }


class Downstream:
    """Fake KB and scorer behind one mock transport. Records calls and can break parts."""

    def __init__(self, kb_down: bool = False, bad_dimensions: tuple[str, ...] = ()) -> None:
        self.kb_down = kb_down
        self.bad = bad_dimensions
        self.searches: list[str] = []
        self.floors: list[float | None] = []
        self.scored: list[str] = []
        self.traces: list[dict[str, Any]] = []

    async def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = json.loads(request.content) if request.content else {}
        if path == "/search":
            if self.kb_down:
                return httpx.Response(503, json={})
            self.searches.append(body["query"])
            self.floors.append(body.get("min_rerank_score"))
            return httpx.Response(
                200, json={"hits": [hit(1), hit(2, "github", "Invoice reminder bot")]}
            )
        if path == "/score":
            await asyncio.sleep(0.15)  # slow enough to prove the agents run in parallel
            self.scored.append(body["dimension"])
            if body["dimension"] in self.bad:
                return httpx.Response(500, json={})
            return httpx.Response(200, json=score_json(body["dimension"]))
        if path == "/traces":
            self.traces.append(body)
            return httpx.Response(200, json={"stored": True})
        return httpx.Response(404)


def clients(down: Downstream) -> tuple[KBClient, ScorerClient, TraceClient]:
    http = httpx.AsyncClient(transport=httpx.MockTransport(down.handler))
    return (
        KBClient(http, "http://kb"),
        ScorerClient(http, "http://scorer"),
        TraceClient(http, "http://ops"),
    )


async def test_validate_returns_six_scores_in_order_and_gate_facts() -> None:
    down = Downstream()
    kb, scorer, traces = clients(down)
    bundle = await validate(
        ValidateRequest(idea=idea(), profile=profile(), run_id="r1"), kb, scorer, traces
    )
    assert [s.dimension for s in bundle.scores] == list(Dimension)
    assert all(not s.abstained for s in bundle.scores)
    assert bundle.run_id == "r1"
    assert bundle.gate_facts.source_count == 2
    assert bundle.gate_facts.platform_count == 2
    assert bundle.gate_facts.estimated_hours == 30
    assert sorted(down.scored) == sorted(d.value for d in Dimension)
    assert len(down.searches) == len(AGENTS) == 4  # each agent searches with its own query
    assert len(set(down.searches)) == 2  # one long demand query, three title queries
    assert sorted(f for f in down.floors if f is not None) == [-9.0, -9.0, -9.0, -7.0]  # per agent floors from calibration


async def test_four_agents_run_in_parallel() -> None:
    down = Downstream()
    kb, scorer, traces = clients(down)
    started = time.monotonic()
    await validate(ValidateRequest(idea=idea(), profile=profile()), kb, scorer, traces)
    assert time.monotonic() - started < 0.15 * 4  # serial would take at least 6 x 0.15 s


async def test_one_failing_agent_only_abstains_its_own_dimensions() -> None:
    down = Downstream(bad_dimensions=("risk",))
    kb, scorer, traces = clients(down)
    bundle = await validate(ValidateRequest(idea=idea(), profile=profile()), kb, scorer, traces)
    by = {s.dimension: s for s in bundle.scores}
    assert by[Dimension.RISK].abstained is True
    assert "could not run" in by[Dimension.RISK].rationale
    assert by[Dimension.DEMAND].abstained is False
    failed = [a for a in bundle.agents if a.error]
    assert [a.agent for a in failed] == ["risk"]


async def test_knowledge_base_down_abstains_everything_without_crashing() -> None:
    down = Downstream(kb_down=True)
    kb, scorer, traces = clients(down)
    bundle = await validate(ValidateRequest(idea=idea(), profile=profile()), kb, scorer, traces)
    assert all(s.abstained for s in bundle.scores)
    assert bundle.gate_facts.source_count == 0
    assert down.scored == []


async def test_traces_are_emitted_per_agent_and_never_break_the_run() -> None:
    down = Downstream()
    kb, scorer, traces = clients(down)
    await validate(ValidateRequest(idea=idea(), profile=profile(), run_id="r7"), kb, scorer, traces)
    assert len(down.traces) == 4
    assert {t["run_id"] for t in down.traces} == {"r7"}
    assert {t["agent"] for t in down.traces} == {a.name for a in AGENTS}
    broken = TraceClient(
        httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500))),
        "http://ops",
    )
    kb2, scorer2, _ = clients(Downstream())
    bundle = await validate(ValidateRequest(idea=idea(), profile=profile()), kb2, scorer2, broken)
    assert len(bundle.scores) == 6


def test_risk_blockers_flag_regulated_ideas() -> None:
    risky = Idea(
        idea_id="x",
        title="Photo diagnosis app",
        description="Gives diagnosis from skin photos using facial recognition.",
        target_user="patients",
        core_features=["diagnosis"],
        estimated_hours=50,
    )
    blockers = risk_blockers(risky)
    assert any("medical" in b for b in blockers)
    assert any("facial" in b for b in blockers)
    assert risk_blockers(idea()) == []


def test_duplicate_detection_uses_close_title_and_features() -> None:
    probe = idea("Invoice reminder bot")
    assert (
        duplicate_product(probe, [("Invoice reminder bot", "sends reminders")])
        == "Invoice reminder bot"
    )
    assert duplicate_product(probe, [("Weather widget", "shows rain")]) is None
    assert duplicate_product(probe, []) is None
    assert similarity("invoice reminder", "invoice reminder") == 1.0
    assert similarity("", "x") == 0.0


def test_gate_facts_count_distinct_cards_and_platforms() -> None:
    evs = [Evidence.model_validate(h["evidence"]) for h in (hit(1), hit(1), hit(2, "github"))]
    facts = gate_facts(idea(), evs, [])
    assert facts.source_count == 2  # the repeated card counts once
    assert facts.platform_count == 2


def test_api_validate_and_probes() -> None:
    down = Downstream()
    app = create_app(transport=httpx.MockTransport(down.handler))
    with TestClient(app) as tc:
        assert tc.get("/health").status_code == 200
        assert tc.get("/ready").status_code == 200
        body = ValidateRequest(idea=idea(), profile=profile()).model_dump(mode="json")
        resp = tc.post("/validate", json=body)
        assert resp.status_code == 200
        assert len(resp.json()["scores"]) == 6
        assert tc.post("/validate", json={"idea": {}}).status_code == 422


@pytest.mark.parametrize("n", [4])
def test_there_are_four_agents_covering_six_dimensions(n: int) -> None:
    assert len(AGENTS) == n
    covered = [d for a in AGENTS for d in a.dimensions]
    assert sorted(covered, key=str) == sorted(Dimension, key=str)


async def test_malformed_hit_abstains_that_agent_instead_of_failing_everything() -> None:
    down = Downstream()
    orig = down.handler

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else {}
        if request.url.path == "/search" and body["query"] == "Invoice reminder bot":
            return httpx.Response(200, json={"hits": [{"nonsense": True}]})
        return await orig(request)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    bundle = await validate(
        ValidateRequest(idea=idea(), profile=profile()),
        KBClient(http, "http://kb"),
        ScorerClient(http, "http://scorer"),
        TraceClient(http, "http://ops"),
    )
    by = {s.dimension: s for s in bundle.scores}
    assert by[Dimension.RISK].abstained is True
    assert by[Dimension.DEMAND].abstained is False


async def test_missing_hours_abstains_feasibility() -> None:
    down = Downstream()
    kb, scorer, traces = clients(down)
    no_hours = idea().model_copy(update={"estimated_hours": None})
    bundle = await validate(ValidateRequest(idea=no_hours, profile=profile()), kb, scorer, traces)
    by = {s.dimension: s for s in bundle.scores}
    assert by[Dimension.FEASIBILITY].abstained is True
    assert "estimated_hours" in by[Dimension.FEASIBILITY].rationale


@pytest.mark.parametrize(
    "text",
    [
        "Rank tenants by their credit history and background checks for landlords",
        "Download paid courses and bypass paywalls",
        "Publish your weight and sleep data on a public leaderboard",
    ],
)
def test_new_risk_blockers(text: str) -> None:
    probe = idea().model_copy(update={"description": text})
    assert risk_blockers(probe)


def test_show_hn_and_launch_hn_cards_count_as_products() -> None:
    from validators_service.agents import is_product_card

    assert is_product_card("hackernews", "Show HN: Invoice reminders")
    assert is_product_card("hackernews", "Launch HN: Acme (YC W24)")
    assert is_product_card("github", "some-repo")
    assert not is_product_card("hackernews", "Ask HN: how do you invoice?")


async def test_scorer_cost_is_summed_per_agent_and_sent_with_the_trace() -> None:
    down = Downstream()
    kb, scorer, traces = clients(down)
    bundle = await validate(ValidateRequest(idea=idea(), profile=profile()), kb, scorer, traces)
    assert sum(a.cost_usd for a in bundle.agents) == pytest.approx(0.006)
    assert sum(t["cost_usd"] for t in down.traces) == pytest.approx(0.006)


def test_duplicate_gate_catches_a_short_clear_copy_but_not_one_shared_word() -> None:
    probe = idea("Invoice reminder bot for freelancers", ["reminders", "templates"])
    assert duplicate_product(probe, [("Show HN: Invoice reminder tool", "x")]) is not None
    assert duplicate_product(probe, [("Invoice", "a generic word only")]) is None
    assert duplicate_product(probe, [("Weather dashboard", "forecasts")]) is None


def test_ready_is_503_when_a_dependency_is_down() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "kb" in request.url.host:
            return httpx.Response(503)
        return httpx.Response(200, json={"status": "ok"})

    with TestClient(create_app(transport=httpx.MockTransport(handler))) as tc:
        assert tc.get("/health").status_code == 200
        assert tc.get("/ready").status_code == 503


def test_score_citing_unknown_evidence_is_abstained_and_partial_ids_are_trimmed() -> None:
    from validators_service.agents import _with_known_evidence

    base = score_json("demand")["score"]
    from idea_schemas import DimensionScore

    sc = DimensionScore.model_validate({**base, "evidence_ids": ["ev:a", "ev:zzz"]})
    assert _with_known_evidence(sc, {"ev:a"}).evidence_ids == ["ev:a"]
    assert _with_known_evidence(sc, {"ev:other"}).abstained is True


def test_risk_blockers_fire_on_exactly_v11_v15_v16_of_the_draft_validate_set() -> None:
    from pathlib import Path

    import yaml

    path = Path(__file__).resolve().parents[3] / "eval" / "validate_set.yaml"
    ideas = yaml.safe_load(path.read_text(encoding="utf-8"))["ideas"]
    fired = {
        i["id"]
        for i in ideas
        if risk_blockers(
            Idea(
                idea_id=i["id"],
                title=i["title"],
                description=i["description"],
                target_user=i["target_user"],
                core_features=i["core_features"],
                estimated_hours=i["estimated_hours"],
            )
        )
    }
    assert fired == {"v11", "v15", "v16"}


async def test_empty_title_search_falls_back_to_the_demand_query() -> None:
    calls: list[dict[str, Any]] = []
    down = Downstream()

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else {}
        if request.url.path == "/search":
            calls.append(body)
            if body["query"] == "Invoice reminder bot":  # the title query finds nothing
                return httpx.Response(200, json={"hits": []})
            return httpx.Response(200, json={"hits": [hit(1), hit(2, "github")]})
        return await down.handler(request)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    bundle = await validate(
        ValidateRequest(idea=idea(), profile=profile()),
        KBClient(http, "http://kb"),
        ScorerClient(http, "http://scorer"),
        TraceClient(http, "http://ops"),
    )
    assert any(c["query"].startswith("freelancers struggle with") and c["min_rerank_score"] == -7.0
               for c in calls)
    assert bundle.gate_facts.source_count >= 1


async def test_demand_agent_adds_filtered_searches_when_one_platform_only() -> None:
    calls: list[dict[str, Any]] = []
    down = Downstream()

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else {}
        if request.url.path == "/search":
            calls.append(body)
            plat = body.get("filters", {}).get("platforms")
            if plat == ["github"]:
                return httpx.Response(200, json={"hits": [hit(9, "github")]})
            return httpx.Response(200, json={"hits": [hit(1)]})  # Hacker News only
        return await down.handler(request)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    bundle = await validate(
        ValidateRequest(idea=idea(), profile=profile()),
        KBClient(http, "http://kb"),
        ScorerClient(http, "http://scorer"),
        TraceClient(http, "http://ops"),
    )
    filtered = [c["filters"]["platforms"] for c in calls if "filters" in c]
    assert ["github"] in filtered
    assert bundle.gate_facts.platform_count == 2


def test_cv_and_resume_are_the_same_product_category() -> None:
    probe = idea("CV builder for students", ["templates", "export"])
    assert duplicate_product(probe, [("Show HN: Resume builder", "x")]) is not None


async def test_evidence_gate_counts_only_cards_at_or_above_the_gate_floor() -> None:
    down = Downstream()

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/search":
            weak = {**hit(1), "rerank_score": -8.5}
            ok = {**hit(2, "github"), "rerank_score": -3.0}
            return httpx.Response(200, json={"hits": [weak, ok]})
        return await down.handler(request)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    bundle = await validate(
        ValidateRequest(idea=idea(), profile=profile()),
        KBClient(http, "http://kb"),
        ScorerClient(http, "http://scorer"),
        TraceClient(http, "http://ops"),
    )
    assert bundle.gate_facts.source_count == 1  # the weak card is not counted for the gate
    assert bundle.gate_facts.platform_count == 1
    assert len(bundle.evidence) == 2  # but the scorers still receive it
