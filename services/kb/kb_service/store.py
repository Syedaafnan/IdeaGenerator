"""Storage interface plus the in-memory implementation used by tests and the CI gate."""

from __future__ import annotations

import math
import re
from collections import Counter
from datetime import UTC, datetime
from typing import Protocol

import numpy as np
from idea_schemas import Card

from kb_service.models import Coverage, Filters

_WORD = re.compile(r"[a-z0-9]+")
STALE_AFTER_HOURS = 24 * 7


class Store(Protocol):
    def upsert(self, cards: list[Card], vectors: np.ndarray) -> tuple[int, int]: ...

    def vector_search(
        self, vector: np.ndarray, k: int, filters: Filters
    ) -> list[tuple[str, float]]: ...

    def text_search(self, query: str, k: int, filters: Filters) -> list[tuple[str, float]]: ...

    def get_many(self, card_ids: list[str]) -> dict[str, Card]: ...

    def all_cards(self) -> list[Card]: ...

    def ping(self) -> bool: ...


def matches(card: Card, f: Filters) -> bool:
    if f.sources and card.source not in f.sources:
        return False
    if f.platforms and card.platform not in f.platforms:
        return False
    if f.niches and (card.niche or "") not in f.niches:
        return False
    if f.date_from and (card.published_at is None or card.published_at < f.date_from):
        return False
    return not (f.date_to and (card.published_at is None or card.published_at > f.date_to))


def tokens(text: str) -> list[str]:
    return _WORD.findall(text.lower())


class MemoryStore:
    """Cosine vector search and BM25 text search over cards held in memory."""

    def __init__(self) -> None:
        self._cards: dict[str, Card] = {}
        self._vectors: dict[str, np.ndarray] = {}

    def upsert(self, cards: list[Card], vectors: np.ndarray) -> tuple[int, int]:
        inserted = updated = 0
        for card, vec in zip(cards, vectors, strict=True):
            if card.card_id in self._cards:
                updated += 1
            else:
                inserted += 1
            self._cards[card.card_id] = card
            self._vectors[card.card_id] = vec
        return inserted, updated

    def vector_search(
        self, vector: np.ndarray, k: int, filters: Filters
    ) -> list[tuple[str, float]]:
        scored = [
            (cid, float(np.dot(vector, self._vectors[cid])))
            for cid, card in self._cards.items()
            if matches(card, filters)
        ]
        scored.sort(key=lambda t: (-t[1], t[0]))
        return scored[:k]

    def text_search(self, query: str, k: int, filters: Filters) -> list[tuple[str, float]]:
        pool = {cid: c for cid, c in self._cards.items() if matches(c, filters)}
        if not pool:
            return []
        docs = {cid: tokens(f"{c.title} {c.text}") for cid, c in pool.items()}
        avg = sum(len(d) for d in docs.values()) / len(docs) or 1.0
        df: Counter[str] = Counter()
        for d in docs.values():
            df.update(set(d))
        n = len(docs)
        k1, b = 1.2, 0.75
        scored: list[tuple[str, float]] = []
        for cid, d in docs.items():
            tf = Counter(d)
            score = 0.0
            for term in set(tokens(query)):
                if term not in tf:
                    continue
                idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
                score += idf * tf[term] * (k1 + 1) / (tf[term] + k1 * (1 - b + b * len(d) / avg))
            if score > 0:
                scored.append((cid, score))
        scored.sort(key=lambda t: (-t[1], t[0]))
        return scored[:k]

    def get_many(self, card_ids: list[str]) -> dict[str, Card]:
        return {cid: self._cards[cid] for cid in card_ids if cid in self._cards}

    def all_cards(self) -> list[Card]:
        return list(self._cards.values())

    def ping(self) -> bool:
        return True


def coverage_of(cards: list[Card], now: datetime | None = None) -> Coverage:
    """Freshness and coverage numbers shared by every store."""
    now = now or datetime.now(UTC)
    published = [c.published_at for c in cards if c.published_at]
    fetched = [c.fetched_at for c in cards]
    year_ago = now.timestamp() - 365 * 86400
    old = sum(1 for p in published if p.timestamp() < year_ago)
    newest_fetch = max(fetched) if fetched else None
    hours = (now - newest_fetch).total_seconds() / 3600 if newest_fetch else None
    return Coverage(
        total=len(cards),
        by_source=dict(Counter(c.source for c in cards)),
        by_platform=dict(Counter(c.platform for c in cards)),
        by_niche=dict(Counter(c.niche or "unassigned" for c in cards)),
        oldest_published=min(published) if published else None,
        newest_published=max(published) if published else None,
        newest_fetched=newest_fetch,
        older_than_year_share=(old / len(published)) if published else 0.0,
        hours_since_last_fetch=hours,
        stale=hours is None or hours > STALE_AFTER_HOURS,
    )
