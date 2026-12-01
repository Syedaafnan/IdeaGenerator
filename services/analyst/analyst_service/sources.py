"""Where the analyst reads cards from. The Postgres source reads the knowledge base table."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

import numpy as np


@dataclass(frozen=True)
class CardRow:
    card_id: str
    source: str
    platform: str
    url: str
    title: str
    text: str
    published_at: datetime | None
    fetched_at: datetime
    embedding: np.ndarray


class CardSource(Protocol):
    def load(self) -> list[CardRow]: ...

    def ping(self) -> bool: ...


class MemorySource:
    """Used by tests and offline runs."""

    def __init__(self, rows: list[CardRow]) -> None:
        self._rows = rows

    def load(self) -> list[CardRow]:
        return list(self._rows)

    def ping(self) -> bool:
        return True


def parse_vector(text: str) -> np.ndarray:
    """pgvector prints a vector as [0.1,0.2,...]."""
    return np.array(text.strip().strip("[]").split(","), dtype=np.float32)


class PgSource:
    """Reads kb_cards (owned by M6). Stored embeddings are reused, nothing is re-embedded."""

    def __init__(self, dsn: str) -> None:
        self._dsn = dsn

    def _connect(self) -> Any:
        import psycopg
        from psycopg.rows import dict_row

        return psycopg.connect(self._dsn, row_factory=dict_row)

    def load(self) -> list[CardRow]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT card_id, source, platform, url, title, body, published_at, fetched_at, "
                "embedding::text AS embedding FROM kb_cards ORDER BY card_id"
            ).fetchall()
        return [
            CardRow(
                card_id=r["card_id"],
                source=r["source"],
                platform=r["platform"],
                url=r["url"],
                title=r["title"],
                text=r["body"],
                published_at=r["published_at"],
                fetched_at=r["fetched_at"],
                embedding=parse_vector(r["embedding"]),
            )
            for r in rows
        ]

    def ping(self) -> bool:
        try:
            with self._connect() as conn:
                conn.execute("SELECT 1")
            return True
        except Exception:
            return False
