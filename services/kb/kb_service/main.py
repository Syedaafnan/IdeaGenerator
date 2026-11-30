"""FastAPI app of the knowledge base."""

from __future__ import annotations

import os

from fastapi import FastAPI, HTTPException
from idea_schemas import Card

from kb_service.config import SearchConfig
from kb_service.embed import Embedder, FastEmbedder, FastReranker, Reranker, card_text
from kb_service.gate import GateBusy, GateSettings, SearchGate
from kb_service.models import (
    Coverage,
    SearchRequest,
    SearchResponse,
    UpsertRequest,
    UpsertResponse,
)
from kb_service.search import Retriever
from kb_service.store import Store, coverage_of


def build_default() -> tuple[Store, Embedder, Reranker]:
    from kb_service.pg_store import PgStore

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        raise RuntimeError("DATABASE_URL is required")
    store = PgStore(dsn)
    store.migrate()
    return store, FastEmbedder(), FastReranker()


def create_app(
    store: Store | None = None,
    embedder: Embedder | None = None,
    reranker: Reranker | None = None,
    config: SearchConfig | None = None,
    gate: SearchGate | None = None,
) -> FastAPI:
    if store is None or embedder is None:
        store, embedder, reranker = build_default()
    retriever = Retriever(store, embedder, reranker, config)
    gate = gate or SearchGate(GateSettings.from_env())

    def busy(exc: GateBusy) -> HTTPException:
        return HTTPException(status_code=503, detail=str(exc), headers={"Retry-After": "5"})

    app = FastAPI(title="M6 Knowledge Base")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready")
    def ready() -> dict[str, str]:
        if not store.ping():
            raise HTTPException(status_code=503, detail="database not reachable")
        return {
            "status": "ready",
            "searches_in_flight": str(gate.in_flight),
            "searches_waiting": str(gate.waiting),
        }

    @app.post("/cards")
    def upsert(body: UpsertRequest) -> UpsertResponse:
        try:
            with gate.slot():  # embedding uses the same model memory as a search
                vectors = embedder.embed([card_text(c.title, c.text) for c in body.cards])
        except GateBusy as exc:
            raise busy(exc) from exc
        inserted, updated = store.upsert(body.cards, vectors)
        return UpsertResponse(inserted=inserted, updated=updated, total=len(body.cards))

    @app.get("/cards/{card_id:path}")
    def get_card(card_id: str) -> Card:
        found = store.get_many([card_id]).get(card_id)
        if found is None:
            raise HTTPException(status_code=404, detail="card not found")
        return found

    @app.post("/search")
    def search(body: SearchRequest) -> SearchResponse:
        try:
            with gate.slot():
                return retriever.search(body)
        except GateBusy as exc:
            raise busy(exc) from exc

    @app.get("/coverage")
    def coverage() -> Coverage:
        return coverage_of(store.all_cards())

    return app
