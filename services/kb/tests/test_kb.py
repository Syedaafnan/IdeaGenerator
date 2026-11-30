from __future__ import annotations

from datetime import UTC, datetime

from fastapi.testclient import TestClient

from kb_service.config import SearchConfig
from kb_service.embed import HashEmbedder, OverlapReranker
from kb_service.models import Filters, SearchRequest
from kb_service.search import Retriever, rrf
from kb_service.store import MemoryStore, coverage_of
from tests.conftest import NOW, make_cards


def retriever(store: MemoryStore, rerank: bool = False) -> Retriever:
    # No relevance floor here: these tests are about ranking and filters (see test_floor.py).
    return Retriever(
        store, HashEmbedder(), OverlapReranker() if rerank else None, SearchConfig.disabled()
    )


def ids(resp) -> list[str]:  # type: ignore[no-untyped-def]
    return [h.card_id for h in resp.hits]


def test_rrf_rewards_agreement() -> None:
    fused = rrf([["a", "b", "c"], ["b", "a", "d"]])
    assert fused["a"] > fused["c"]
    assert fused["b"] > fused["d"]
    assert set(fused) == {"a", "b", "c", "d"}


def test_text_search_finds_keywords(store: MemoryStore) -> None:
    resp = retriever(store).search(SearchRequest(query="invoice reminders", mode="text", k=3))
    assert ids(resp)[0] in {"hackernews:1", "stackexchange:5", "github:3"}
    assert all(h.text_rank is not None and h.vector_rank is None for h in resp.hits)


def test_vector_search_finds_related(store: MemoryStore) -> None:
    resp = retriever(store).search(SearchRequest(query="meal planner grocery", mode="vector", k=1))
    assert ids(resp) == ["hackernews:2"]


def test_hybrid_has_both_ranks_and_citation_evidence(store: MemoryStore) -> None:
    resp = retriever(store).search(SearchRequest(query="late invoice reminders", k=5))
    top = resp.hits[0]
    assert top.vector_rank is not None
    assert top.text_rank is not None
    assert top.evidence.evidence_id == f"ev:{top.card_id}"
    assert top.evidence.card_id == top.card_id
    assert resp.reranked is False


def test_rerank_changes_order_by_reranker_score(store: MemoryStore) -> None:
    resp = retriever(store, rerank=True).search(
        SearchRequest(query="open source invoice generator", k=3, rerank=True)
    )
    assert resp.reranked is True
    assert resp.hits[0].card_id == "github:3"
    scores = [h.rerank_score for h in resp.hits]
    assert scores == sorted(scores, reverse=True)  # type: ignore[type-var]


def test_filter_by_source_platform_niche(store: MemoryStore) -> None:
    r = retriever(store)
    by_source = r.search(SearchRequest(query="invoice", filters=Filters(sources=["github"])))
    assert {h.source for h in by_source.hits} == {"github"}
    by_niche = r.search(SearchRequest(query="invoice", filters=Filters(niches=["finance"])))
    assert {h.niche for h in by_niche.hits} == {"finance"}
    by_platform = r.search(SearchRequest(query="invoice", filters=Filters(platforms=["hn"])))
    assert {h.platform for h in by_platform.hits} == {"hn"}


def test_filter_by_date(store: MemoryStore) -> None:
    r = retriever(store)
    recent = r.search(
        SearchRequest(query="invoice", filters=Filters(date_from=datetime(2026, 1, 1, tzinfo=UTC)))
    )
    assert recent.hits
    assert all(h.published_at and h.published_at.year == 2026 for h in recent.hits)
    old = r.search(
        SearchRequest(query="invoice", filters=Filters(date_to=datetime(2025, 12, 31, tzinfo=UTC)))
    )
    assert ids(old)[0] == "github:3"


def test_no_match_returns_empty(store: MemoryStore) -> None:
    resp = retriever(store).search(
        SearchRequest(query="invoice", mode="text", filters=Filters(sources=["nowhere"]))
    )
    assert resp.hits == []
    assert resp.count == 0


def test_upsert_is_idempotent(embedder: HashEmbedder) -> None:
    s = MemoryStore()
    cards = make_cards()
    vecs = embedder.embed([c.title for c in cards])
    assert s.upsert(cards, vecs) == (6, 0)
    assert s.upsert(cards, vecs) == (0, 6)
    assert len(s.all_cards()) == 6


def test_coverage_numbers() -> None:
    cov = coverage_of(make_cards(), now=NOW)
    assert cov.total == 6
    assert cov.by_source == {"hackernews": 2, "github": 2, "stackexchange": 2}
    assert cov.by_niche["finance"] == 3
    assert cov.oldest_published is not None
    assert cov.stale is False
    assert 0 < cov.older_than_year_share < 1


def test_coverage_marks_old_data_stale() -> None:
    later = datetime(2027, 1, 1, tzinfo=UTC)
    assert coverage_of(make_cards(), now=later).stale is True
    assert coverage_of([], now=NOW).stale is True


def test_api_endpoints(app) -> None:  # type: ignore[no-untyped-def]
    with TestClient(app) as tc:
        assert tc.get("/health").status_code == 200
        assert tc.get("/ready").status_code == 200
        resp = tc.post("/search", json={"query": "invoice reminders", "k": 2})
        assert resp.status_code == 200
        body = resp.json()
        assert body["count"] == 2
        assert body["hits"][0]["evidence"]["evidence_id"].startswith("ev:")
        assert tc.post("/search", json={"query": ""}).status_code == 422
        assert tc.post("/search", json={"query": "x", "k": 99}).status_code == 422
        card = tc.get("/cards/hackernews:1")
        assert card.status_code == 200
        assert card.json()["card_id"] == "hackernews:1"
        assert tc.get("/cards/nope").status_code == 404
        cov = tc.get("/coverage").json()
        assert cov["total"] == 6


def test_api_upsert_new_card(app) -> None:  # type: ignore[no-untyped-def]
    card = make_cards()[0].model_copy(update={"card_id": "hackernews:99", "content_hash": "x"})
    with TestClient(app) as tc:
        resp = tc.post("/cards", json={"cards": [card.model_dump(mode="json")]})
        assert resp.json() == {"inserted": 1, "updated": 0, "total": 1}
        again = tc.post("/cards", json={"cards": [card.model_dump(mode="json")]})
        assert again.json()["updated"] == 1
