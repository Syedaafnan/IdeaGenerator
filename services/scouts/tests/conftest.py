from __future__ import annotations

from datetime import UTC, datetime

from idea_schemas import Card


def make_card(
    native: str,
    title: str,
    text: str = "some descriptive text for the card",
    source: str = "hackernews",
    platform: str = "hn",
) -> Card:
    return Card(
        card_id=f"{source}:{native}",
        source=source,
        platform=platform,
        url=f"https://example.com/{native}",
        title=title,
        text=text,
        fetched_at=datetime(2026, 11, 28, tzinfo=UTC),
        content_hash=f"hash-{native}-{title}",
    )
