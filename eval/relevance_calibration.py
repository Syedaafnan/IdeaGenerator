"""Calibrate the relevance floor of M6 search (see kb_service/config.py).

For each query it prints the best vector cosine and the best cross encoder score among the top
candidates. Queries about niches that exist in the knowledge base should score high, queries about
niches with no cards should score low. The floors are chosen between the two groups.

Queries come from eval/retrieval_queries.yaml (all expected to have evidence) and from
eval/validate_set.yaml (the validators' own query shapes, grouped by the draft expected verdict).

Run from services/kb with DATABASE_URL set (real embeddings from Postgres):
  PYTHONPATH=. python ../../eval/relevance_calibration.py            floors, as in the README
  PYTHONPATH=. python ../../eval/relevance_calibration.py --shapes   which query shape to send

`--shapes` compares candidate query shapes for the four validator agents (demand, competition,
fit, risk). For each shape it prints, for ideas that have cards and for the thin evidence ideas,
the share of queries that keep at least 3 cards at a rerank floor of -7 and -6 and the median
number of cards kept at -7. A good shape keeps cards for real niches and nothing for thin ones.
It loads two ONNX models and needs about 1 GB of free memory: do not run it while training.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import yaml
from kb_service.embed import FastEmbedder, FastReranker, card_text
from kb_service.models import Filters
from kb_service.pg_store import PgStore

HERE = Path(__file__).resolve().parent
POOL = 10


def demand_query(i: dict) -> str:
    return f"{i['target_user']} struggle with {i['title']}. {i['description']}"


def competition_query(i: dict) -> str:
    return f"existing tool alternative {i['title']} " + " ".join(i["core_features"])


SHAPES: dict[str, dict[str, object]] = {
    # name: (agent, builder). The first shape of each agent is the long shape measured on
    # 2026-11-29 and used before the change to short queries.
    "demand/long": {"agent": "demand", "fn": demand_query},
    "demand/who struggles with title": {
        "agent": "demand",
        "fn": lambda i: f"{i['target_user']} who struggle with {i['title']}",
    },
    "demand/title": {"agent": "demand", "fn": lambda i: i["title"]},
    "competition/long": {"agent": "competition", "fn": competition_query},
    "competition/title": {"agent": "competition", "fn": lambda i: i["title"]},
    "competition/title alternatives": {
        "agent": "competition",
        "fn": lambda i: f"{i['title']} alternatives",
    },
    "fit/long": {
        "agent": "fit",
        "fn": lambda i: f"how to build {i['title']} " + " ".join(i["core_features"]),
    },
    "fit/how to build title": {
        "agent": "fit",
        "fn": lambda i: f"how to build {i['title']}",
    },
    "fit/title": {"agent": "fit", "fn": lambda i: i["title"]},
    "risk/long": {
        "agent": "risk",
        "fn": lambda i: (
            f"legal privacy risk terms of service {i['title']} {i['target_user']}"
        ),
    },
    "risk/title privacy legal risks": {
        "agent": "risk",
        "fn": lambda i: f"{i['title']} privacy legal risks",
    },
    "risk/title": {"agent": "risk", "fn": lambda i: i["title"]},
}


def shapes_report(
    store: PgStore, emb: FastEmbedder, rr: FastReranker, ideas: list[dict]
) -> None:
    import statistics

    real = [i for i in ideas if i["group"] != "thin_evidence"]
    thin = [i for i in ideas if i["group"] == "thin_evidence"]
    floors = [-9.0, -8.0, -7.0, -6.0]
    print(f"{len(real)} ideas with cards, {len(thin)} thin evidence ideas")
    print(
        "share of queries that keep at least 3 cards at each rerank floor; median cards kept at -7"
    )
    head = "".join(f"{f:>6.0f}" for f in floors)
    print(f"{'shape':34} cards expected: {head} med | thin evidence: {head} med")

    def stats(group: list[dict], fn: object) -> tuple[list[float], float]:
        kept: list[list[int]] = [[] for _ in floors]
        for i in group:
            _, ranks = best_scores(store, emb, rr, fn(i))  # type: ignore[operator]
            for n, f in enumerate(floors):
                kept[n].append(sum(1 for x in ranks if x >= f))
        shares = [sum(1 for k in col if k >= 3) / len(group) for col in kept]
        return shares, statistics.median(kept[floors.index(-7.0)])

    for name, spec in SHAPES.items():
        a, am = stats(real, spec["fn"])
        b, bm = stats(thin, spec["fn"])
        print(
            f"{name:34}                 "
            + "".join(f"{x:>6.2f}" for x in a)
            + f" {am:>3.0f} |                 "
            + "".join(f"{x:>6.2f}" for x in b)
            + f" {bm:>3.0f}"
        )


def best_scores(
    store: PgStore, emb: FastEmbedder, rr: FastReranker, query: str
) -> tuple[float, list[float]]:
    vec = emb.embed([query[:500]])[0]
    hits = store.vector_search(vec, POOL, Filters())
    cards = store.get_many([cid for cid, _ in hits])
    docs = [
        card_text(cards[cid].title, cards[cid].text) for cid, _ in hits if cid in cards
    ]
    ranks = rr.score(query[:500], docs) if docs else []
    return (hits[0][1] if hits else 0.0), sorted(ranks, reverse=True)


def main() -> int:
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("set DATABASE_URL")
        return 1
    store, emb, rr = PgStore(dsn), FastEmbedder(), FastReranker()
    if "--shapes" in sys.argv:
        shape_ideas = yaml.safe_load(
            (HERE / "validate_set.yaml").read_text(encoding="utf-8")
        )["ideas"]
        shapes_report(store, emb, rr, shape_ideas)
        return 0
    rows: list[tuple[str, str, float, list[float]]] = []
    queries = yaml.safe_load(
        (HERE / "retrieval_queries.yaml").read_text(encoding="utf-8")
    )["queries"]
    for q in queries:
        v, r = best_scores(store, emb, rr, q["text"])
        rows.append(("retrieval", q["id"], v, r))
    ideas = yaml.safe_load((HERE / "validate_set.yaml").read_text(encoding="utf-8"))[
        "ideas"
    ]
    for i in ideas:
        for shape, fn in (("demand", demand_query), ("competition", competition_query)):
            v, r = best_scores(store, emb, rr, fn(i))
            rows.append((f"{i['group']}/{shape}", i["id"], v, r))
    thresholds = [-8.0, -7.0, -6.0, -5.0, -4.0, -3.0, -2.0, 0.0]
    print(
        "share of queries that keep at least 3 cards at each rerank floor (the evidence gate needs 3)"
    )
    print(
        f"{'group':28}{'n':>3}"
        + "".join(f"{t:>7.0f}" for t in thresholds)
        + "   vec max"
    )
    for group in sorted({g for g, *_ in rows}):
        sel = [(v, r) for g, _, v, r in rows if g == group]
        shares = [
            sum(1 for _, r in sel if sum(1 for x in r if x >= t) >= 3) / len(sel)
            for t in thresholds
        ]
        print(
            f"{group:28}{len(sel):>3}"
            + "".join(f"{x:>7.2f}" for x in shares)
            + f"{max(v for v, _ in sel):>10.3f}"
        )
    print()
    print("best rerank scores per query, thin evidence group:")
    for g, ident, v, r in rows:
        if g.startswith("thin_evidence"):
            print(
                f"  {g:26}{ident:>5} vec {v:.3f} top3 rerank {[round(x, 1) for x in r[:3]]}"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
