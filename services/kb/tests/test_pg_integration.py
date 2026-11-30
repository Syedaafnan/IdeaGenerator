"""Runs only when KB_TEST_DATABASE_URL points at a Postgres with the pgvector extension.

Start one with: docker run -d -p 55432:5432 -e POSTGRES_PASSWORD=test pgvector/pgvector:pg16
Then: KB_TEST_DATABASE_URL=postgresql://postgres:test@localhost:55432/postgres pytest
"""

from __future__ import annotations

import os
from datetime import UTC, datetime

import pytest

from kb_service.config import SearchConfig
from kb_service.embed import HashEmbedder
from kb_service.models import Filters, SearchRequest
from kb_service.pg_store import PgStore
from kb_service.search import Retriever
from tests.conftest import make_cards

DSN = os.environ.get("KB_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(DSN is None, reason="KB_TEST_DATABASE_URL not set")


@pytest.fixture
def pg() -> PgStore:
    assert DSN
    store = PgStore(DSN)
    store.migrate()
    with store._connect() as conn:
        conn.execute("TRUNCATE kb_cards")
    cards = make_cards()
    store.upsert(cards, HashEmbedder().embed([f"{c.title}\n{c.text}" for c in cards]))
    return store


def test_ping_and_counts(pg: PgStore) -> None:
    assert pg.ping() is True
    assert len(pg.all_cards()) == 6


def test_upsert_reports_inserted_and_updated(pg: PgStore) -> None:
    cards = make_cards()
    vecs = HashEmbedder().embed([c.title for c in cards])
    assert pg.upsert(cards, vecs) == (0, 6)


def test_hybrid_search_and_filters(pg: PgStore) -> None:
    r = Retriever(pg, HashEmbedder(), None, SearchConfig.disabled())
    resp = r.search(SearchRequest(query="late invoice reminders", k=3))
    assert resp.hits
    assert resp.hits[0].evidence.card_id == resp.hits[0].card_id
    github_only = r.search(SearchRequest(query="invoice", filters=Filters(sources=["github"])))
    assert {h.source for h in github_only.hits} == {"github"}
    recent = r.search(
        SearchRequest(query="invoice", filters=Filters(date_from=datetime(2026, 1, 1, tzinfo=UTC)))
    )
    assert recent.hits
    assert all(h.published_at and h.published_at.year == 2026 for h in recent.hits)


def test_text_search_uses_full_text_index(pg: PgStore) -> None:
    found = pg.text_search("flashcards vocabulary", 5, Filters())
    assert found
    assert found[0][0] == "github:6"


def test_thin_evidence_query_returns_nothing_on_real_postgres(pg: PgStore) -> None:
    r = Retriever(pg, HashEmbedder(), None, SearchConfig(min_vector_score=0.3))
    thin = r.search(
        SearchRequest(query="water test log for home aquarium fish tanks", k=8, rerank=False)
    )
    assert thin.hits == []
    assert thin.dropped_below_floor > 0
    related = r.search(SearchRequest(query="late invoice reminders", k=8, rerank=False))
    assert related.count >= 1
