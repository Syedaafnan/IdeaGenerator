"""Snapshot store: one JSON line per card. Re-running adds only new cards."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from idea_schemas import Card


class SnapshotStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def load(self) -> list[Card]:
        if not self.path.exists():
            return []
        cards: list[Card] = []
        # Split on newline only: str.splitlines also splits on U+2028 and similar characters
        # that can appear inside card text, which would break a JSON line in two.
        for line in self.path.read_text(encoding="utf-8").split("\n"):
            if line.strip():
                cards.append(Card.model_validate_json(line))
        return cards

    def append(self, cards: Iterable[Card]) -> int:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        count = 0
        with self.path.open("a", encoding="utf-8", newline="\n") as handle:
            for card in cards:
                handle.write(card.model_dump_json() + "\n")
                count += 1
        return count
