"""The relevance floor: a niche with no cards must return nothing, not the k nearest cards."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from kb_service.config import (
    DEFAULT_MIN_RERANK_SCORE,
    DEFAULT_MIN_VECTOR_SCORE,
    SearchConfig,
)
from kb_service.embed import HashEmbedder, OverlapReranker
from kb_service.main import create_app
from kb_service.models import SearchRequest
from kb_service.search import Retriever
from kb_service.store import MemoryStore

THIN = "water test log for home aquarium fish tanks"  # no card is about this
RELATED = "late invoice reminders for freelancers"
FLOOR = SearchConfig(min_vector_score=0.3, min_rerank_score=0.3)


def retriever(store: MemoryStore, rerank: bool = False) -> Retriever:
    return Retriever(store, HashEmbedder(), OverlapReranker() if rerank else None, FLOOR)


def test_thin_evidence_query_returns_nothing_when_not_reranked(store: MemoryStore) -> None:
    resp = retriever(store).search(SearchRequest(query=THIN, k=8, rerank=False))
    assert resp.hits == []
    assert resp.count == 0
    assert resp.dropped_below_floor > 0  # candidates existed, none was relevant enough
    assert resp.floor == {"min_vector_score": 0.3}


def test_thin_evidence_query_returns_nothing_when_reranked(store: MemoryStore) -> None:
    resp = retriever(store, rerank=True).search(SearchRequest(query=THIN, k=8, rerank=True))
    assert resp.hits == []
    assert resp.dropped_below_floor > 0
    assert resp.floor == {"min_rerank_score": 0.3}


def test_related_query_keeps_its_relevant_cards(store: MemoryStore) -> None:
    resp = retriever(store).search(SearchRequest(query=RELATED, k=8, rerank=False))
    assert resp.count >= 2
    assert {h.card_id for h in resp.hits} >= {"hackernews:1", "github:3"}
    assert all(h.vector_score is not None and h.vector_score >= 0.3 for h in resp.hits)


def test_reranked_hits_all_clear_the_rerank_floor(store: MemoryStore) -> None:
    resp = retriever(store, rerank=True).search(SearchRequest(query=RELATED, k=8, rerank=True))
    assert resp.count >= 1
    assert all(h.rerank_score is not None and h.rerank_score >= 0.3 for h in resp.hits)


def test_floor_can_be_turned_off_per_request(store: MemoryStore) -> None:
    resp = retriever(store).search(SearchRequest(query=THIN, k=3, rerank=False, apply_floor=False))
    assert resp.count == 3  # the old behaviour: always the nearest cards
    assert resp.floor is None
    assert resp.dropped_below_floor == 0


def test_request_can_set_its_own_limit(store: MemoryStore) -> None:
    strict = retriever(store).search(
        SearchRequest(query=RELATED, k=8, rerank=False, min_vector_score=0.99)
    )
    assert strict.count == 0
    assert strict.floor == {"min_vector_score": 0.99}
    loose = retriever(store).search(
        SearchRequest(query=THIN, k=8, rerank=False, min_vector_score=-1.0)
    )
    assert loose.count > 0


def test_text_only_search_without_rerank_has_no_floor(store: MemoryStore) -> None:
    resp = retriever(store).search(SearchRequest(query="invoice", mode="text", rerank=False))
    assert resp.count > 0
    assert resp.floor is None  # a keyword score has no absolute scale to cut at


def test_a_card_found_only_by_text_does_not_pass_the_vector_floor(store: MemoryStore) -> None:
    # The query shares one word with a card ("habits") but is about something else. The text list
    # finds that card, the vector list does not rank it highly, so it has no usable vector score.
    query = "habits of migrating birds across the northern hemisphere in winter"
    unfiltered = retriever(store).search(
        SearchRequest(query=query, k=8, rerank=False, apply_floor=False)
    )
    assert "stackexchange:4" in {h.card_id for h in unfiltered.hits}
    floored = retriever(store).search(SearchRequest(query=query, k=8, rerank=False))
    assert "stackexchange:4" not in {h.card_id for h in floored.hits}


def test_api_reports_the_floor_and_the_dropped_count(
    store: MemoryStore, embedder: HashEmbedder
) -> None:
    app = create_app(store, embedder, OverlapReranker(), FLOOR)
    with TestClient(app) as tc:
        thin = tc.post("/search", json={"query": THIN, "k": 8, "rerank": False}).json()
        assert thin["count"] == 0
        assert thin["dropped_below_floor"] > 0
        assert thin["floor"] == {"min_vector_score": 0.3}
        related = tc.post("/search", json={"query": RELATED, "k": 8, "rerank": False}).json()
        assert related["count"] >= 2
        assert related["hits"][0]["vector_score"] is not None


def test_config_defaults_and_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("KB_MIN_VECTOR_SCORE", raising=False)
    monkeypatch.delenv("KB_MIN_RERANK_SCORE", raising=False)
    cfg = SearchConfig.from_env()
    assert cfg.min_vector_score == DEFAULT_MIN_VECTOR_SCORE
    assert cfg.min_rerank_score == DEFAULT_MIN_RERANK_SCORE
    monkeypatch.setenv("KB_MIN_VECTOR_SCORE", "0.62")
    monkeypatch.setenv("KB_MIN_RERANK_SCORE", "-1.5")
    cfg = SearchConfig.from_env()
    assert (cfg.min_vector_score, cfg.min_rerank_score) == (0.62, -1.5)
    monkeypatch.setenv("KB_MIN_VECTOR_SCORE", "high")
    with pytest.raises(RuntimeError):
        SearchConfig.from_env()
    monkeypatch.setenv("KB_MIN_VECTOR_SCORE", "")
    assert SearchConfig.from_env().min_vector_score == DEFAULT_MIN_VECTOR_SCORE


def test_disabled_config_never_drops_anything(store: MemoryStore) -> None:
    r = Retriever(store, HashEmbedder(), OverlapReranker(), SearchConfig.disabled())
    assert r.search(SearchRequest(query=THIN, k=3, rerank=True)).count == 3
    assert r.search(SearchRequest(query=THIN, k=3, rerank=False)).count == 3
