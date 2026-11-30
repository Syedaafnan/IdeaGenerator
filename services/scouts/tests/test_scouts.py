from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from idea_schemas import Card

from scouts.client import ToolClient, ToolError
from scouts.config import ScoutConfig, SourcePlan, load_config
from scouts.dedupe import Deduper, normalise_title, normalise_url
from scouts.main import create_app
from scouts.runner import run_all
from scouts.store import SnapshotStore
from tests.conftest import make_card

Handler = Callable[[httpx.Request], httpx.Response]


async def no_sleep(_: float) -> None:
    return None


def tool_handler(responses: dict[str, list[Card] | httpx.Response]) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        value = responses.get(f"{body['source']}|{body['query']}", [])
        if isinstance(value, httpx.Response):
            return value
        cards = [c.model_dump(mode="json") for c in value]
        return httpx.Response(
            200,
            json={
                "source": body["source"],
                "query": body["query"],
                "status": "ok",
                "count": len(cards),
                "cards": cards,
            },
        )

    return handler


def make_client(handler: Handler, retries: int = 2) -> tuple[ToolClient, httpx.AsyncClient]:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    client = ToolClient(
        http, "http://tools", max_retries=retries, backoff_seconds=0.0, sleep=no_sleep
    )
    return client, http


def cfg_of(*plans: SourcePlan) -> ScoutConfig:
    return ScoutConfig(sources=list(plans), min_text_chars=10, max_text_chars=40)


def test_normalise() -> None:
    assert normalise_title("  Hello,  WORLD!! ") == "hello world"
    assert normalise_url("http://www.Example.com/a/") == "https://example.com/a"


def test_deduper_by_id_hash_and_title() -> None:
    a = make_card("1", "Same Title")
    d = Deduper()
    assert d.is_new(a)
    assert not d.is_new(a)  # same id
    assert not d.is_new(make_card("2", "same   title!"))  # same normalised title and platform
    other = make_card("3", "Same Title", source="github", platform="github")
    assert d.is_new(other)


async def test_run_dedupes_across_queries_and_truncates(tmp_path: Path) -> None:
    c1 = make_card("1", "Invoice tool", text="x" * 100)
    c2 = make_card("2", "Budget app")
    client, http = make_client(tool_handler({"hackernews|a": [c1, c2], "hackernews|b": [c1]}))
    store = SnapshotStore(tmp_path / "cards.jsonl")
    cfg = cfg_of(SourcePlan(name="hackernews", queries=["a", "b"], pause_seconds=0))
    report = await run_all(cfg, client, store, sleep=no_sleep)
    await http.aclose()
    src = report.sources[0]
    assert (src.fetched, src.added, src.duplicates) == (3, 2, 1)
    saved = store.load()
    assert len(saved) == 2
    assert max(len(c.text) for c in saved) == 40


async def test_rerun_adds_nothing(tmp_path: Path) -> None:
    handler = tool_handler({"hackernews|a": [make_card("1", "Invoice tool")]})
    store = SnapshotStore(tmp_path / "cards.jsonl")
    cfg = cfg_of(SourcePlan(name="hackernews", queries=["a"], pause_seconds=0))
    for expected in (1, 0):
        client, http = make_client(handler)
        report = await run_all(cfg, client, store, sleep=no_sleep)
        await http.aclose()
        assert report.total_added == expected
    assert len(store.load()) == 1


async def test_short_cards_dropped(tmp_path: Path) -> None:
    client, http = make_client(tool_handler({"hackernews|a": [make_card("1", "T", text="hi")]}))
    report = await run_all(
        cfg_of(SourcePlan(name="hackernews", queries=["a"], pause_seconds=0)),
        client,
        SnapshotStore(tmp_path / "c.jsonl"),
        sleep=no_sleep,
    )
    await http.aclose()
    assert report.sources[0].too_short == 1
    assert report.total_added == 0


async def test_retry_on_429_then_success() -> None:
    attempts = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["n"] += 1
        if attempts["n"] < 3:
            return httpx.Response(429, headers={"Retry-After": "0"}, json={})
        return httpx.Response(200, json={"status": "ok", "cards": []})

    client, http = make_client(handler, retries=3)
    outcome = await client.search("github", "x", 5)
    await http.aclose()
    assert attempts["n"] == 3
    assert outcome.cards == []


async def test_failure_is_isolated_per_source_and_query(tmp_path: Path) -> None:
    repo = make_card("9", "Repo idea", source="github", platform="github")
    handler = tool_handler(
        {
            "github|bad": httpx.Response(500, json={}),
            "github|ok": [repo],
            "hackernews|a": [make_card("1", "Invoice tool")],
        }
    )
    client, http = make_client(handler, retries=1)
    cfg = cfg_of(
        SourcePlan(name="github", queries=["bad", "ok"], pause_seconds=0),
        SourcePlan(name="hackernews", queries=["a"], pause_seconds=0),
    )
    report = await run_all(cfg, client, SnapshotStore(tmp_path / "c.jsonl"), sleep=no_sleep)
    await http.aclose()
    by = {s.source: s for s in report.sources}
    assert len(by["github"].failures) == 1
    assert by["github"].added == 1
    assert by["hackernews"].added == 1
    assert report.total_added == 2


async def test_tool_error_raised_for_client_error() -> None:
    client, http = make_client(lambda r: httpx.Response(404, json={}))
    with pytest.raises(ToolError):
        await client.search("nope", "x", 1)
    await http.aclose()


async def test_skipped_source_stops_early(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"status": "skipped", "reason": "token missing", "cards": []}
        )

    client, http = make_client(handler)
    report = await run_all(
        cfg_of(SourcePlan(name="producthunt", queries=["a", "b"], pause_seconds=0)),
        client,
        SnapshotStore(tmp_path / "c.jsonl"),
        sleep=no_sleep,
    )
    await http.aclose()
    assert report.sources[0].skipped_reason == "token missing"
    assert report.sources[0].queries_run == 1


def test_default_config_loads_three_sources(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TOOLS_URL", raising=False)
    cfg = load_config()
    assert {"hackernews", "github", "stackexchange"} <= {s.name for s in cfg.sources}
    assert all(len(s.queries) >= 40 for s in cfg.sources)


def test_tools_url_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TOOLS_URL", "http://tools:8000")
    assert load_config().tools_url == "http://tools:8000"


def test_api_health_run_and_unknown_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SNAPSHOT_PATH", str(tmp_path / "cards.jsonl"))
    handler = tool_handler({"hackernews|a": [make_card("1", "Invoice tool")]})
    cfg = cfg_of(SourcePlan(name="hackernews", queries=["a"], pause_seconds=0))
    app = create_app(cfg, transport=httpx.MockTransport(handler))
    with TestClient(app) as tc:
        assert tc.get("/health").status_code == 200
        assert tc.get("/ready").status_code == 200
        assert tc.get("/status").json()["has_run"] is False
        assert tc.post("/run", json={"sources": ["zzz"]}).status_code == 400
        resp = tc.post("/run", json={})
        assert resp.status_code == 200
        assert resp.json()["total_added"] == 1
        assert tc.get("/status").json()["has_run"] is True


def test_snapshot_survives_unicode_line_separator_in_card_text(tmp_path: Path) -> None:
    store = SnapshotStore(tmp_path / "cards.jsonl")
    card = make_card(
        "1", "Odd text", text=f"first part{chr(0x2028)}second part{chr(0x2029)}third part"
    )
    store.append([card])
    loaded = store.load()
    assert len(loaded) == 1
    assert loaded[0].text == card.text
