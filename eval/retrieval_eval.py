"""Retrieval quality for M6 on hand-written queries.

Two steps:
  pool   build the candidate pool for every query (top results of all methods) so a person
         can mark which cards are relevant. Writes eval/retrieval_pool.yaml.
  eval   read eval/retrieval_labels.yaml (query id -> relevant card ids) and print recall at 5
         and MRR for vector only, text only, hybrid and hybrid plus rerank.

Backend: DATABASE_URL (Postgres, real embeddings) or the snapshot in memory when it is unset.
Run from services/kb so that `kb_service` is importable:
  python ../../eval/retrieval_eval.py pool
  python ../../eval/retrieval_eval.py eval
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any

import yaml
from idea_schemas import Card
from kb_service.embed import (
    Embedder,
    FastEmbedder,
    FastReranker,
    HashEmbedder,
    OverlapReranker,
    Reranker,
    card_text,
)
from kb_service.models import SearchRequest
from kb_service.search import Retriever
from kb_service.store import MemoryStore, Store

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
QUERIES = HERE / "retrieval_queries.yaml"
POOL = HERE / "retrieval_pool.yaml"
LABELS = HERE / "retrieval_labels.yaml"
SNAPSHOT = ROOT / "jobs" / "ingestion" / "snapshots" / "cards.jsonl"
METHODS: dict[str, dict[str, Any]] = {
    "vector": {"mode": "vector", "rerank": False},
    "text": {"mode": "text", "rerank": False},
    "hybrid": {"mode": "hybrid", "rerank": False},
    "hybrid+rerank": {"mode": "hybrid", "rerank": True},
}


def build_backend(fast: bool) -> tuple[Store, Embedder, Reranker]:
    dsn = os.environ.get("DATABASE_URL")
    if dsn:
        from kb_service.pg_store import PgStore

        return PgStore(dsn), FastEmbedder(), FastReranker()
    cards = [
        Card.model_validate_json(line)
        for line in SNAPSHOT.read_text(encoding="utf-8").split("\n")
        if line.strip()
    ]
    embedder: Embedder = HashEmbedder() if fast else FastEmbedder()
    store = MemoryStore()
    for start in range(0, len(cards), 64):
        batch = cards[start : start + 64]
        store.upsert(batch, embedder.embed([card_text(c.title, c.text) for c in batch]))
    return store, embedder, OverlapReranker() if fast else FastReranker()


def load_queries() -> list[dict[str, str]]:
    data = yaml.safe_load(QUERIES.read_text(encoding="utf-8"))
    return list(data["queries"])


def run_pool(args: argparse.Namespace) -> int:
    store, embedder, reranker = build_backend(args.fast)
    retriever = Retriever(store, embedder, reranker)
    pool: list[dict[str, Any]] = []
    for q in load_queries():
        seen: dict[str, dict[str, str]] = {}
        for params in METHODS.values():
            resp = retriever.search(SearchRequest(query=q["text"], k=10, **params))
            for hit in resp.hits:
                seen.setdefault(
                    hit.card_id,
                    {
                        "card_id": hit.card_id,
                        "title": hit.title,
                        "snippet": hit.snippet[:200],
                    },
                )
        pool.append(
            {"id": q["id"], "text": q["text"], "candidates": list(seen.values())}
        )
    POOL.write_text(
        yaml.safe_dump({"pool": pool}, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    print(
        f"wrote {POOL} with {len(pool)} queries, {sum(len(p['candidates']) for p in pool)} candidates"
    )
    return 0


def metrics(
    ranked: list[str], relevant: set[str], k: int = 5
) -> tuple[float, float, float]:
    """Recall at k (capped at k / |relevant|), precision at k and reciprocal rank."""
    hits = len(set(ranked[:k]) & relevant)
    recall = hits / len(relevant)
    precision = hits / k
    rr = next(
        (1.0 / i for i, cid in enumerate(ranked, start=1) if cid in relevant), 0.0
    )
    return recall, precision, rr


def run_eval(args: argparse.Namespace) -> int:
    if not LABELS.exists():
        print(
            "no labels yet: label eval/retrieval_pool.yaml into eval/retrieval_labels.yaml"
        )
        return 0 if args.allow_missing else 1
    labels: dict[str, list[str]] = yaml.safe_load(LABELS.read_text(encoding="utf-8"))[
        "labels"
    ]
    store, embedder, reranker = build_backend(args.fast)
    retriever = Retriever(store, embedder, reranker)
    usable = [q for q in load_queries() if labels.get(q["id"])]
    print(f"{len(usable)} labelled queries of {len(load_queries())}")
    results: dict[str, tuple[float, float, float]] = {}
    for name, params in METHODS.items():
        recalls: list[float] = []
        precs: list[float] = []
        rrs: list[float] = []
        for q in usable:
            resp = retriever.search(
                SearchRequest(query=q["text"], k=5, apply_floor=args.floor, **params)
            )
            r, pr, rr = metrics([h.card_id for h in resp.hits], set(labels[q["id"]]))
            recalls.append(r)
            precs.append(pr)
            rrs.append(rr)
        n = len(recalls)
        results[name] = (sum(recalls) / n, sum(precs) / n, sum(rrs) / n)
    print(f"{'method':16}{'recall@5':>10}{'prec@5':>8}{'MRR':>8}")
    for name, (recall, prec, mrr) in results.items():
        print(f"{name:16}{recall:>10.3f}{prec:>8.3f}{mrr:>8.3f}")
    floor = args.min_recall
    if floor is not None and results["hybrid+rerank"][0] < floor:
        print(
            f"FAIL: hybrid+rerank recall@5 {results['hybrid+rerank'][0]:.3f} below {floor}"
        )
        return 1
    pfloor = args.min_precision
    if pfloor is not None and results["hybrid+rerank"][1] < pfloor:
        print(
            f"FAIL: hybrid+rerank precision@5 {results['hybrid+rerank'][1]:.3f} below {pfloor}"
        )
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["pool", "eval"])
    parser.add_argument(
        "--fast", action="store_true", help="hash embedder and overlap reranker"
    )
    parser.add_argument("--allow-missing", action="store_true")
    parser.add_argument(
        "--floor",
        action="store_true",
        help="apply the relevance floor of kb_service/config.py (off by default so the numbers "
        "stay comparable with earlier runs)",
    )
    parser.add_argument("--min-recall", type=float, default=None)
    parser.add_argument("--min-precision", type=float, default=None)
    args = parser.parse_args()
    return run_pool(args) if args.command == "pool" else run_eval(args)


if __name__ == "__main__":
    sys.exit(main())
