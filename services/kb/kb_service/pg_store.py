"""Postgres with pgvector: HNSW vector index plus full-text search (tsvector, GIN)."""

from __future__ import annotations

import re
from typing import Any

import numpy as np
import psycopg
from idea_schemas import Card
from psycopg.rows import dict_row

from kb_service.embed import DIM
from kb_service.models import Filters

SCHEMA = f"""
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS kb_cards (
    card_id      text PRIMARY KEY,
    source       text NOT NULL,
    platform     text NOT NULL,
    url          text NOT NULL,
    title        text NOT NULL,
    body         text NOT NULL,
    niche        text,
    published_at timestamptz,
    fetched_at   timestamptz NOT NULL,
    content_hash text NOT NULL,
    embedding    vector({DIM}) NOT NULL,
    tsv          tsvector GENERATED ALWAYS AS
                 (to_tsvector('english', title || ' ' || body)) STORED
);
CREATE INDEX IF NOT EXISTS kb_cards_tsv ON kb_cards USING gin (tsv);
CREATE INDEX IF NOT EXISTS kb_cards_embedding ON kb_cards USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS kb_cards_source ON kb_cards (source);
CREATE INDEX IF NOT EXISTS kb_cards_published ON kb_cards (published_at);
CREATE INDEX IF NOT EXISTS kb_cards_niche ON kb_cards (niche);
"""

_WORD = re.compile(r"[a-z0-9]+")


def vector_literal(vec: np.ndarray) -> str:
    return "[" + ",".join(f"{float(x):.7f}" for x in vec) + "]"


def or_tsquery(query: str) -> str:
    """Natural language to an OR query, so one missing word does not empty the result."""
    words = sorted(set(_WORD.findall(query.lower())))
    return " | ".join(words)


def where_clause(f: Filters) -> tuple[str, list[Any]]:
    parts: list[str] = []
    params: list[Any] = []
    if f.sources:
        parts.append("source = ANY(%s)")
        params.append(f.sources)
    if f.platforms:
        parts.append("platform = ANY(%s)")
        params.append(f.platforms)
    if f.niches:
        parts.append("coalesce(niche, '') = ANY(%s)")
        params.append(f.niches)
    if f.date_from:
        parts.append("published_at >= %s")
        params.append(f.date_from)
    if f.date_to:
        parts.append("published_at <= %s")
        params.append(f.date_to)
    return (" AND " + " AND ".join(parts)) if parts else "", params


def row_to_card(row: dict[str, Any]) -> Card:
    return Card(
        card_id=row["card_id"],
        source=row["source"],
        platform=row["platform"],
        url=row["url"],
        title=row["title"],
        text=row["body"],
        niche=row["niche"],
        published_at=row["published_at"],
        fetched_at=row["fetched_at"],
        content_hash=row["content_hash"],
    )


class PgStore:
    def __init__(self, dsn: str) -> None:
        self._dsn = dsn

    def _connect(self) -> psycopg.Connection[dict[str, Any]]:
        return psycopg.connect(self._dsn, row_factory=dict_row)

    def migrate(self) -> None:
        with self._connect() as conn:
            conn.execute(SCHEMA)

    def upsert(self, cards: list[Card], vectors: np.ndarray) -> tuple[int, int]:
        inserted = updated = 0
        with self._connect() as conn:
            for card, vec in zip(cards, vectors, strict=True):
                row = conn.execute(
                    """
                    INSERT INTO kb_cards (card_id, source, platform, url, title, body, niche,
                        published_at, fetched_at, content_hash, embedding)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::vector)
                    ON CONFLICT (card_id) DO UPDATE SET
                        source = EXCLUDED.source, platform = EXCLUDED.platform,
                        url = EXCLUDED.url, title = EXCLUDED.title, body = EXCLUDED.body,
                        niche = EXCLUDED.niche, published_at = EXCLUDED.published_at,
                        fetched_at = EXCLUDED.fetched_at, content_hash = EXCLUDED.content_hash,
                        embedding = EXCLUDED.embedding
                    RETURNING (xmax = 0) AS inserted
                    """,
                    (
                        card.card_id,
                        card.source,
                        card.platform,
                        card.url,
                        card.title,
                        card.text,
                        card.niche,
                        card.published_at,
                        card.fetched_at,
                        card.content_hash,
                        vector_literal(vec),
                    ),
                ).fetchone()
                if row and row["inserted"]:
                    inserted += 1
                else:
                    updated += 1
        return inserted, updated

    def vector_search(
        self, vector: np.ndarray, k: int, filters: Filters
    ) -> list[tuple[str, float]]:
        clause, params = where_clause(filters)
        sql = (
            "SELECT card_id, 1 - (embedding <=> %s::vector) AS score FROM kb_cards "
            f"WHERE true{clause} ORDER BY embedding <=> %s::vector LIMIT %s"
        )
        lit = vector_literal(vector)
        with self._connect() as conn:
            rows = conn.execute(sql, [lit, *params, lit, k]).fetchall()
        return [(r["card_id"], float(r["score"])) for r in rows]

    def text_search(self, query: str, k: int, filters: Filters) -> list[tuple[str, float]]:
        tsq = or_tsquery(query)
        if not tsq:
            return []
        clause, params = where_clause(filters)
        sql = (
            "SELECT card_id, ts_rank_cd(tsv, to_tsquery('english', %s)) AS score FROM kb_cards "
            f"WHERE tsv @@ to_tsquery('english', %s){clause} ORDER BY score DESC, card_id LIMIT %s"
        )
        with self._connect() as conn:
            rows = conn.execute(sql, [tsq, tsq, *params, k]).fetchall()
        return [(r["card_id"], float(r["score"])) for r in rows]

    def get_many(self, card_ids: list[str]) -> dict[str, Card]:
        if not card_ids:
            return {}
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT card_id, source, platform, url, title, body, niche, published_at, "
                "fetched_at, content_hash FROM kb_cards WHERE card_id = ANY(%s)",
                (card_ids,),
            ).fetchall()
        return {r["card_id"]: row_to_card(r) for r in rows}

    def all_cards(self) -> list[Card]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT card_id, source, platform, url, title, body, niche, published_at, "
                "fetched_at, content_hash FROM kb_cards"
            ).fetchall()
        return [row_to_card(r) for r in rows]

    def ping(self) -> bool:
        try:
            with self._connect() as conn:
                conn.execute("SELECT 1")
        except psycopg.Error:
            return False
        return True
