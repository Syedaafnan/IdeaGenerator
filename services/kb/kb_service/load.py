"""Load a card snapshot (JSON lines) into the knowledge base: embed and index.

Example: python -m kb_service.load ../../jobs/ingestion/snapshots/cards.jsonl
Needs env DATABASE_URL. Safe to repeat: existing cards are updated, never duplicated.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from idea_schemas import Card

from kb_service.embed import FastEmbedder, card_text
from kb_service.pg_store import PgStore

BATCH = 64


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) != 1:
        print("usage: python -m kb_service.load SNAPSHOT.jsonl")
        return 2
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("DATABASE_URL is required")
        return 2
    cards = [
        Card.model_validate_json(line)
        # split on newline only: str.splitlines also splits on U+2028 and similar
        # characters that can appear inside card text.
        for line in Path(args[0]).read_text(encoding="utf-8").split("\n")
        if line.strip()
    ]
    store = PgStore(dsn)
    store.migrate()
    embedder = FastEmbedder()
    inserted = updated = 0
    for start in range(0, len(cards), BATCH):
        batch = cards[start : start + BATCH]
        vectors = embedder.embed([card_text(c.title, c.text) for c in batch])
        i, u = store.upsert(batch, vectors)
        inserted += i
        updated += u
        print(f"{start + len(batch)}/{len(cards)}", flush=True)
    print(f"inserted {inserted}, updated {updated}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
