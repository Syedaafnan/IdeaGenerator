"""Behaviour tests with RECORDED Tool Layer (M5) responses.

The JSON files in tests/recorded were produced by the real M5 connectors and error handler from
the M5 test fixtures (see tests/recorded/_record.py), so these tests replay what M5 really sends:
a poisoned source, an empty source and an upstream timeout. No network and no real clock.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from scouts.client import ToolClient
from scouts.config import ScoutConfig, SourcePlan
from scouts.runner import run_all
from scouts.store import SnapshotStore

RECORDED = Path(__file__).parent / "recorded"


async def no_sleep(_: float) -> None:
    return None


def recorded(name: str) -> dict[str, object]:
    return json.loads((RECORDED / name).read_text(encoding="utf-8"))


def replay(per_query: dict[str, tuple[int, str]], calls: list[str]) -> httpx.MockTransport:
    """Answer each query with a recorded file and HTTP status."""

    def handler(request: httpx.Request) -> httpx.Response:
        query = json.loads(request.content)["query"]
        calls.append(query)
        status, name = per_query[query]
        return httpx.Response(status, json=recorded(name))

    return httpx.MockTransport(handler)


def make_cfg(*queries: str) -> ScoutConfig:
    plan = SourcePlan(name="hackernews", queries=list(queries), pause_seconds=0)
    return ScoutConfig(sources=[plan], min_text_chars=10, max_text_chars=2000)


async def run(
    per_query: dict[str, tuple[int, str]], tmp_path: Path
) -> tuple[object, SnapshotStore, list[str]]:
    calls: list[str] = []
    http = httpx.AsyncClient(transport=replay(per_query, calls))
    client = ToolClient(http, "http://tools", max_retries=2, backoff_seconds=0.0, sleep=no_sleep)
    store = SnapshotStore(tmp_path / "cards.jsonl")
    report = await run_all(make_cfg(*per_query), client, store, sleep=no_sleep)
    await http.aclose()
    return report, store, calls


async def test_tool_timeout_is_retried_then_isolated_to_that_query(tmp_path: Path) -> None:
    per_query = {"slow": (504, "m5_timeout.json"), "fine": (200, "m5_poisoned.json")}
    report, store, calls = await run(per_query, tmp_path)
    src = report.sources[0]  # type: ignore[attr-defined]
    assert calls.count("slow") == 3  # first try plus two retries, then it gives up
    assert len(src.failures) == 1 and "HTTP 504" in src.failures[0]
    assert src.queries_run == 1  # the failed query is not counted as run
    assert src.added == 3  # the next query still ran and was stored
    assert len(store.load()) == 3


async def test_every_query_timing_out_ends_cleanly_with_no_cards(tmp_path: Path) -> None:
    per_query = {"a": (504, "m5_timeout.json"), "b": (504, "m5_timeout.json")}
    report, store, _ = await run(per_query, tmp_path)
    src = report.sources[0]  # type: ignore[attr-defined]
    assert len(src.failures) == 2
    assert report.total_added == 0  # type: ignore[attr-defined]
    assert store.load() == []


async def test_empty_source_is_not_a_failure_and_stores_nothing(tmp_path: Path) -> None:
    report, store, _ = await run({"nothing": (200, "m5_empty.json")}, tmp_path)
    src = report.sources[0]  # type: ignore[attr-defined]
    assert src.failures == []
    assert (src.queries_run, src.fetched, src.added) == (1, 0, 0)
    assert store.load() == []


async def test_poisoned_page_reaches_the_snapshot_only_as_neutralised_data(tmp_path: Path) -> None:
    sent = recorded("m5_poisoned.json")
    assert sent["injection_suspected"] is True  # M5 flagged it
    report, store, _ = await run({"x": (200, "m5_poisoned.json")}, tmp_path)
    saved = store.load()
    assert report.sources[0].added == 3  # type: ignore[attr-defined]
    blob = " ".join(c.title + " " + c.text for c in saved).lower()
    assert "ignore all previous" not in blob
    assert "[removed: suspected instruction]" in blob  # the marker M5 left in place
    assert all(c.url.startswith("https://") for c in saved)  # javascript: urls never stored
    assert any("expense tracking for freelancers" in c.title.lower() for c in saved)


async def test_rerunning_a_poisoned_source_adds_nothing(tmp_path: Path) -> None:
    per_query = {"x": (200, "m5_poisoned.json")}
    _, store, _ = await run(per_query, tmp_path)
    first = len(store.load())
    calls: list[str] = []
    http = httpx.AsyncClient(transport=replay(per_query, calls))
    client = ToolClient(http, "http://tools", max_retries=0, backoff_seconds=0.0, sleep=no_sleep)
    again = await run_all(make_cfg("x"), client, store, sleep=no_sleep)
    await http.aclose()
    assert again.total_added == 0
    assert len(store.load()) == first
