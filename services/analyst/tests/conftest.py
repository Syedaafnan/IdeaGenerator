from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pytest
from fastapi.testclient import TestClient

from analyst_service.main import create_app, load_config
from analyst_service.models import AnalystConfig
from analyst_service.sources import CardRow, MemorySource

DIM = 16
NOW = datetime(2026, 11, 28, tzinfo=UTC)


def vec(topic: int, rng: np.random.Generator) -> np.ndarray:
    v = np.zeros(DIM, dtype=np.float32)
    v[topic] = 1.0
    return v + rng.normal(0, 0.05, DIM).astype(np.float32)


def small_config(**over: object) -> AnalystConfig:
    base = load_config()
    data = base.model_dump()
    data.update(
        {
            "k": 3,
            "min_cluster_size": 5,
            "min_window_cards": 6,
            "min_recent_cards": 3,
            "saturated_min_launches": 10,
            "gap_min_demand": 5,
        }
    )
    data.update(over)
    return AnalystConfig(**data)


def make_rows() -> list[CardRow]:
    """Three topics.
    A invoicing: rising, many questions, few launches, three sources (a real gap).
    B habit tracking: crowded with launches, no growth (saturated).
    C sql questions: one source only (never a gap).
    As of 2026-11-15, so recent is 2026-06..2026-11 and prior is 2025-12..2026-05.
    """
    rng = np.random.default_rng(3)
    rows: list[CardRow] = []
    n = 0

    def add(topic: int, source: str, title: str, text: str, year: int, month: int) -> None:
        nonlocal n
        n += 1
        rows.append(
            CardRow(
                card_id=f"{source}:{n}",
                source=source,
                platform={"hackernews": "hn"}.get(source, source),
                url=f"https://example.com/{n}",
                title=title,
                text=text,
                published_at=datetime(year, month, 10, tzinfo=UTC),
                fetched_at=NOW,
                embedding=vec(topic, rng),
            )
        )

    for i in range(20):  # A recent
        src = ["hackernews", "stackexchange", "hackernews", "stackexchange", "github"][i % 5]
        title = (
            "Ask HN: how do I send invoice reminders?"
            if src == "hackernews"
            else (
                "Invoice reminder tool for freelancers"
                if src == "github"
                else "How can I automate invoice payment reminders"
            )
        )
        add(0, src, title, "invoice freelance payment late reminder invoice", 2026, 6 + i % 6)
    for i in range(4):  # A prior
        add(
            0,
            "stackexchange",
            "How do I chase an invoice payment",
            "invoice freelance payment",
            2026,
            1 + i,
        )
    for i in range(14):  # B, same amount recent and prior, mostly launches
        src = ["github", "github", "hackernews"][i % 3]
        title = "Show HN: habit tracker" if src == "hackernews" else "habit-tracker-app"
        add(1, src, title, "habit tracking streak routine habit", 2026, 6 if i % 2 else 2)
    for i in range(10):  # C, stack exchange only
        add(
            2,
            "stackexchange",
            "How do I join two sql tables",
            "sql database table query join",
            2026,
            1 + i % 10,
        )
    return rows


@pytest.fixture()
def rows() -> list[CardRow]:
    return make_rows()


@pytest.fixture()
def cfg() -> AnalystConfig:
    return small_config()


@pytest.fixture()
def client(rows: list[CardRow], cfg: AnalystConfig) -> TestClient:
    return TestClient(create_app(MemorySource(rows), cfg))
