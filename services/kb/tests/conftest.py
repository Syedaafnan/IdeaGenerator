from __future__ import annotations

from datetime import UTC, datetime

import pytest
from idea_schemas import Card

from kb_service.config import SearchConfig
from kb_service.embed import HashEmbedder, OverlapReranker
from kb_service.main import create_app
from kb_service.store import MemoryStore

NOW = datetime(2026, 11, 28, tzinfo=UTC)

CARDS = [
    (
        "1",
        "hackernews",
        "hn",
        "Invoice reminders for freelancers",
        "Freelancers chase late invoices and need automatic reminders.",
        "finance",
        datetime(2026, 10, 1, tzinfo=UTC),
    ),
    (
        "2",
        "hackernews",
        "hn",
        "Meal planning app for busy families",
        "Weekly meal planner with grocery lists for families.",
        "food",
        datetime(2026, 9, 1, tzinfo=UTC),
    ),
    (
        "3",
        "github",
        "github",
        "open source invoice generator",
        "A self hosted invoice generator for small business owners.",
        "finance",
        datetime(2025, 1, 1, tzinfo=UTC),
    ),
    (
        "4",
        "stackexchange",
        "stackexchange",
        "How to track habits with a spreadsheet",
        "I want to track daily habits and streaks.",
        "wellbeing",
        datetime(2024, 5, 1, tzinfo=UTC),
    ),
    (
        "5",
        "stackexchange",
        "stackexchange",
        "Late payment reminder email template",
        "Template for reminding clients about overdue invoices.",
        "finance",
        datetime(2026, 11, 1, tzinfo=UTC),
    ),
    (
        "6",
        "github",
        "github",
        "Language learning flashcards",
        "Spaced repetition flashcards for learning vocabulary.",
        "education",
        None,
    ),
]


def make_cards() -> list[Card]:
    return [
        Card(
            card_id=f"{source}:{native}",
            source=source,
            platform=platform,
            url=f"https://example.com/{native}",
            title=title,
            text=text,
            niche=niche,
            published_at=published,
            fetched_at=NOW,
            content_hash=f"h{native}",
        )
        for native, source, platform, title, text, niche, published in CARDS
    ]


@pytest.fixture
def embedder() -> HashEmbedder:
    return HashEmbedder()


@pytest.fixture
def store(embedder: HashEmbedder) -> MemoryStore:
    s = MemoryStore()
    cards = make_cards()
    s.upsert(cards, embedder.embed([f"{c.title}\n{c.text}" for c in cards]))
    return s


@pytest.fixture
def app(store: MemoryStore, embedder: HashEmbedder):  # type: ignore[no-untyped-def]
    # The floor is tested on its own in test_floor.py, the other tests run without it.
    return create_app(store, embedder, OverlapReranker(), SearchConfig.disabled())
