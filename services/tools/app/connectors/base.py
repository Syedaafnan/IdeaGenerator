"""Connector base: typed output (Card) and sanitising of every text field."""

from __future__ import annotations

import hashlib
import json
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from typing import Any

from idea_schemas import Card

from app.errors import FetchError
from app.fetcher import Fetcher, RawResponse
from app.models import Removal
from app.sanitiser import MAX_REMOVALS, sanitise


class Cleaner:
    """Sanitises text fields and remembers what was removed across a whole search."""

    def __init__(self) -> None:
        self.removed: list[Removal] = []
        self.suspected = False

    def __call__(self, text: str | None) -> str:
        if not text:
            return ""
        result = sanitise(text)
        self.suspected = self.suspected or result.injection_suspected
        room = MAX_REMOVALS - len(self.removed)
        self.removed.extend(result.removed[: max(room, 0)])
        return result.text


def parse_json(raw: RawResponse) -> Any:
    try:
        return json.loads(raw.text)
    except ValueError:
        raise FetchError(
            "bad_upstream_payload", "The source did not return valid JSON.", 502
        ) from None


def parse_time(value: object) -> datetime | None:
    """Accept ISO strings and unix seconds. Always return an aware UTC datetime or None."""
    try:
        if isinstance(value, bool):
            return None
        if isinstance(value, int | float):
            return datetime.fromtimestamp(float(value), UTC)
        if isinstance(value, str) and value:
            parsed = datetime.fromisoformat(value)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    except (ValueError, OverflowError, OSError):
        return None
    return None


def safe_url(url: object, fallback: str) -> str:
    if isinstance(url, str) and url.lower().startswith(("https://", "http://")):
        return url
    return fallback


def as_text(value: object) -> str:
    return value if isinstance(value, str) else ""


def make_card(
    *,
    source: str,
    platform: str,
    native_id: object,
    url: str,
    title: str,
    text: str,
    niche: str | None = None,
    published_at: datetime | None = None,
) -> Card:
    content_hash = hashlib.sha256(f"{title}\n{text}".encode()).hexdigest()
    return Card(
        card_id=f"{source}:{native_id}",
        source=source,
        platform=platform,
        url=url,
        title=title,
        text=text,
        niche=niche,
        published_at=published_at,
        fetched_at=datetime.now(UTC),
        content_hash=content_hash,
    )


class Connector(ABC):
    name: str
    platform: str
    domains: tuple[str, ...]

    def unavailable_reason(self) -> str | None:
        """Return why this source is skipped (for example a missing token), else None."""
        return None

    @abstractmethod
    async def search(
        self, fetcher: Fetcher, query: str, limit: int, clean: Cleaner
    ) -> list[Card]: ...
