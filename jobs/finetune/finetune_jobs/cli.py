"""Pipeline commands.

python -m finetune_jobs.cli ideas      invent ideas from the scout topics (local model)
python -m finetune_jobs.cli examples   retrieve evidence from the knowledge base, build examples
python -m finetune_jobs.cli label      draft labels with a local model (resumable)
python -m finetune_jobs.cli split      split by idea and write the file to hand-check
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
from pathlib import Path
from typing import Any

import yaml

from finetune_jobs.examples import build_examples
from finetune_jobs.ideas import generate_ideas
from finetune_jobs.jsonl import append_jsonl, read_jsonl, write_jsonl
from finetune_jobs.labeler import draft_label, to_training_row
from finetune_jobs.providers import make_chat
from finetune_jobs.splits import pick_for_checking, split_rows

ROOT = Path(__file__).resolve().parents[3]
DATA = Path(__file__).resolve().parents[1] / "data"
SCOUT_CONFIG = ROOT / "services" / "scouts" / "config" / "scouts-config.yaml"
IDEAS = DATA / "ideas.jsonl"
EXAMPLES = DATA / "examples.jsonl"
LABELLED = DATA / "labelled.jsonl"
CHECK_CSV = DATA / "to_check.csv"
DRAFT_MODEL = "llama3.1:8b"


def topics() -> list[str]:
    cfg = yaml.safe_load(SCOUT_CONFIG.read_text(encoding="utf-8"))
    return [str(q) for q in cfg["sources"][0]["queries"]]


def cmd_ideas(args: argparse.Namespace) -> int:
    chosen = topics()[: args.topics] if args.topics else topics()
    existing = read_jsonl(IDEAS)  # resume: keep what was already made
    skip = {(i["topic"], i["style"]) for i in existing}
    chat = make_chat(args.provider, args.model, 0.8)
    ideas = generate_ideas(chosen, chat, on_idea=lambda i: append_jsonl(IDEAS, i), skip=skip)
    print(f"wrote {len(ideas)} ideas to {IDEAS}")
    return 0 if ideas else 1


def kb_search() -> Any:
    """Evidence search over the knowledge base (needs DATABASE_URL)."""
    sys.path.insert(0, str(ROOT / "services" / "kb"))
    from kb_service.embed import FastEmbedder, FastReranker
    from kb_service.models import SearchRequest
    from kb_service.pg_store import PgStore
    from kb_service.search import Retriever

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        raise SystemExit("DATABASE_URL is required (the knowledge base)")
    retriever = Retriever(PgStore(dsn), FastEmbedder(), FastReranker())

    def search(query: str, k: int) -> list[dict[str, Any]]:
        hits = retriever.search(SearchRequest(query=query, k=k)).hits
        return [
            {
                "evidence_id": h.evidence.evidence_id,
                "card_id": h.card_id,
                "source": h.source,
                "platform": h.platform,
                "snippet": h.snippet,
            }
            for h in hits
        ]

    return search


def cmd_examples(_: argparse.Namespace) -> int:
    ideas = read_jsonl(IDEAS)
    examples = build_examples(ideas, kb_search())
    write_jsonl(EXAMPLES, examples)
    print(f"wrote {len(examples)} examples for {len(ideas)} ideas to {EXAMPLES}")
    return 0


def cmd_label(args: argparse.Namespace) -> int:
    examples = read_jsonl(EXAMPLES)
    done = {r["example_id"] for r in read_jsonl(LABELLED)}
    todo = [e for e in examples if e["example_id"] not in done]
    if args.limit:
        todo = todo[: args.limit]

    chat = make_chat(args.provider, args.model, 0.2)
    failed = 0
    for i, example in enumerate(todo, start=1):
        label = draft_label(example, chat)
        if label is None:
            failed += 1
            continue
        append_jsonl(LABELLED, to_training_row(example, label, f"{args.provider}:{args.model}"))
        if i % 25 == 0:
            print(f"{i}/{len(todo)} drafted, {failed} failed", flush=True)
    print(
        f"drafted {len(todo) - failed}, failed {failed}, total in file {len(read_jsonl(LABELLED))}"
    )
    return 0


def cmd_split(args: argparse.Namespace) -> int:
    rows = read_jsonl(LABELLED)
    parts = split_rows(rows)
    for name, part in parts.items():
        write_jsonl(DATA / f"{name}.jsonl", part)
        print(f"{name}: {len(part)} examples, {len({r['idea_id'] for r in part})} ideas")
    picks = pick_for_checking(rows, args.check)
    with CHECK_CSV.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "example_id",
                "dimension",
                "idea_title",
                "idea_description",
                "evidence",
                "draft_score",
                "draft_confidence",
                "draft_rationale",
                "your_score",
                "your_note",
            ]
        )
        for r in picks:
            lab = r["label"]
            writer.writerow(
                [
                    r["example_id"],
                    r["dimension"],
                    r["idea_title"],
                    r["idea_description"],
                    r["evidence_brief"],
                    "abstain" if lab.get("abstain") else lab["score"],
                    lab.get("confidence", ""),
                    lab.get("rationale", ""),
                    "",
                    "",
                ]
            )
    print(f"wrote {len(picks)} rows to hand-check in {CHECK_CSV}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="finetune_jobs")
    sub = parser.add_subparsers(dest="command", required=True)
    ideas = sub.add_parser("ideas")
    ideas.add_argument("--model", default=DRAFT_MODEL)
    ideas.add_argument("--provider", choices=["ollama", "gemini"], default="ollama")
    ideas.add_argument("--topics", type=int, default=0, help="use only the first N topics")
    ideas.set_defaults(func=cmd_ideas)
    sub.add_parser("examples").set_defaults(func=cmd_examples)
    label = sub.add_parser("label")
    label.add_argument("--model", default=DRAFT_MODEL)
    label.add_argument("--provider", choices=["ollama", "gemini"], default="ollama")
    label.add_argument("--limit", type=int, default=0)
    label.set_defaults(func=cmd_label)
    split = sub.add_parser("split")
    split.add_argument("--check", type=int, default=70)
    split.set_defaults(func=cmd_split)
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
