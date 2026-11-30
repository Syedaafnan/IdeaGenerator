"""The concurrency gate: the model heavy work of the KB runs one (or two) at a time."""

from __future__ import annotations

import threading
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from kb_service.config import SearchConfig
from kb_service.embed import HashEmbedder, OverlapReranker
from kb_service.gate import GateBusy, GateSettings, SearchGate
from kb_service.main import create_app
from kb_service.store import MemoryStore
from tests.conftest import make_cards


def run_threads(gate: SearchGate, workers: int) -> int:
    """Run `workers` threads through the gate and return the most that were inside at once."""
    inside = 0
    peak = 0
    lock = threading.Lock()

    def work() -> None:
        nonlocal inside, peak
        with gate.slot():
            with lock:
                inside += 1
                peak = max(peak, inside)
            time.sleep(0.03)
            with lock:
                inside -= 1

    threads = [threading.Thread(target=work) for _ in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return peak


def test_default_is_one_search_at_a_time() -> None:
    gate = SearchGate(GateSettings.from_env({}))
    assert gate.settings.max_concurrent == 1
    assert run_threads(gate, 8) == 1
    assert gate.peak_in_flight == 1
    assert gate.in_flight == 0 and gate.waiting == 0  # everything is released afterwards


def test_a_configured_limit_of_two_allows_two() -> None:
    gate = SearchGate(GateSettings(max_concurrent=2, queue_timeout_seconds=10))
    assert run_threads(gate, 8) == 2


def test_a_request_that_waits_too_long_is_refused() -> None:
    gate = SearchGate(GateSettings(max_concurrent=1, queue_timeout_seconds=0.05))
    with gate.slot(), pytest.raises(GateBusy), gate.slot():
        pass
    assert gate.refused == 1
    with gate.slot():  # the slot is free again, and the refused call did not leak one
        assert gate.in_flight == 1


def test_waiting_requests_are_counted() -> None:
    gate = SearchGate(GateSettings(max_concurrent=1, queue_timeout_seconds=5))
    release = threading.Event()
    started = threading.Event()

    def holder() -> None:
        with gate.slot():
            started.set()
            release.wait(2)

    t = threading.Thread(target=holder)
    t.start()
    started.wait(2)
    waiter_done = threading.Event()

    def wait_for_slot() -> None:
        with gate.slot():
            waiter_done.set()

    waiter = threading.Thread(target=wait_for_slot)
    waiter.start()
    deadline = time.monotonic() + 2
    while gate.waiting < 1 and time.monotonic() < deadline:
        time.sleep(0.005)
    assert gate.waiting == 1
    release.set()
    t.join()
    waiter.join()
    assert waiter_done.is_set() and gate.waiting == 0


def test_settings_from_the_environment() -> None:
    cfg = GateSettings.from_env(
        {"KB_MAX_CONCURRENT_SEARCHES": "2", "KB_SEARCH_QUEUE_TIMEOUT_SECONDS": "30"}
    )
    assert (cfg.max_concurrent, cfg.queue_timeout_seconds) == (2, 30.0)
    assert GateSettings.from_env({"KB_MAX_CONCURRENT_SEARCHES": ""}).max_concurrent == 1
    for bad in (
        {"KB_MAX_CONCURRENT_SEARCHES": "0"},
        {"KB_MAX_CONCURRENT_SEARCHES": "many"},
        {"KB_SEARCH_QUEUE_TIMEOUT_SECONDS": "0"},
    ):
        with pytest.raises(RuntimeError):
            GateSettings.from_env(bad)


class WatchingEmbedder(HashEmbedder):
    """Records how many requests held a gate slot while the model ran."""

    def __init__(self) -> None:
        self.gate: SearchGate | None = None
        self.in_flight_seen: list[int] = []

    def embed(self, texts: list[str]) -> np.ndarray:
        assert self.gate is not None
        self.in_flight_seen.append(self.gate.in_flight)
        return super().embed(texts)


def make_app(gate: SearchGate, embedder: HashEmbedder | None = None) -> TestClient:
    embedder = embedder or HashEmbedder()
    store = MemoryStore()
    cards = make_cards()
    store.upsert(cards, HashEmbedder().embed([f"{c.title}\n{c.text}" for c in cards]))
    app = create_app(store, embedder, OverlapReranker(), SearchConfig.disabled(), gate)
    return TestClient(app)


def test_search_and_upload_run_inside_a_slot() -> None:
    gate = SearchGate(GateSettings())
    watcher = WatchingEmbedder()
    watcher.gate = gate
    client = make_app(gate, watcher)
    assert client.post("/search", json={"query": "invoice reminders"}).status_code == 200
    card = make_cards()[0].model_copy(update={"card_id": "hackernews:77", "content_hash": "z"})
    assert client.post("/cards", json={"cards": [card.model_dump(mode="json")]}).status_code == 200
    assert watcher.in_flight_seen == [1, 1]  # the model ran while a slot was held
    assert gate.in_flight == 0


def test_a_full_gate_gives_503_with_retry_after_on_search_and_upload() -> None:
    gate = SearchGate(GateSettings(max_concurrent=1, queue_timeout_seconds=0.05))
    client = make_app(gate)
    with gate.slot():
        busy = client.post("/search", json={"query": "invoice"})
        assert busy.status_code == 503
        assert busy.headers["retry-after"] == "5"
        assert "already running" in busy.json()["detail"]
        card = make_cards()[0].model_dump(mode="json")
        assert client.post("/cards", json={"cards": [card]}).status_code == 503
        assert client.get("/health").status_code == 200  # probes never wait for a slot
        assert client.get("/ready").status_code == 200
    assert client.post("/search", json={"query": "invoice"}).status_code == 200


def test_a_failed_search_still_releases_its_slot() -> None:
    class Boom(HashEmbedder):
        def embed(self, texts: list[str]) -> np.ndarray:
            raise RuntimeError("model crashed")

    gate = SearchGate(GateSettings(max_concurrent=1, queue_timeout_seconds=0.05))
    client = make_app(gate, Boom())
    with pytest.raises(RuntimeError):
        client.post("/search", json={"query": "invoice"})
    assert gate.in_flight == 0
    with gate.slot():
        pass


def test_ready_reports_the_gate_counters() -> None:
    body = make_app(SearchGate(GateSettings())).get("/ready").json()
    assert body["searches_in_flight"] == "0" and body["searches_waiting"] == "0"
