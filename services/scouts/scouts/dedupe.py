"""Duplicate handling: the same idea reached through two queries or two runs is stored once."""

from __future__ import annotations

import re
from collections.abc import Iterable
from urllib.parse import urlsplit, urlunsplit

from idea_schemas import Card

_WORDS = re.compile(r"[^a-z0-9]+")


def normalise_title(title: str) -> str:
    return _WORDS.sub(" ", title.lower()).strip()


def normalise_url(url: str) -> str:
    parts = urlsplit(url.strip())
    host = parts.netloc.lower().removeprefix("www.")
    return urlunsplit(("https", host, parts.path.rstrip("/"), parts.query, ""))


def card_keys(card: Card) -> tuple[str, str, str]:
    """Three keys: native id, content hash, and platform plus normalised title."""
    return (
        card.card_id,
        card.content_hash,
        f"{card.platform}|{normalise_title(card.title)}",
    )


class Deduper:
    def __init__(self, existing: Iterable[Card] = ()) -> None:
        self._seen: set[str] = set()
        for card in existing:
            self._seen.update(card_keys(card))

    def is_new(self, card: Card) -> bool:
        keys = card_keys(card)
        if any(k in self._seen for k in keys):
            return False
        self._seen.update(keys)
        return True
