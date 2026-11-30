"""Run the scouts: per-source loops in parallel, retries, failure isolation, dedupe, snapshot."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from idea_schemas import Card
from pydantic import BaseModel, Field

from scouts.client import ToolClient, ToolError
from scouts.config import ScoutConfig, SourcePlan
from scouts.dedupe import Deduper
from scouts.store import SnapshotStore


class SourceReport(BaseModel):
    source: str
    queries_run: int = 0
    fetched: int = 0
    added: int = 0
    duplicates: int = 0
    too_short: int = 0
    failures: list[str] = Field(default_factory=list)
    skipped_reason: str | None = None


class RunReport(BaseModel):
    sources: list[SourceReport]
    total_added: int
    total_in_snapshot: int


def prepare(card: Card, cfg: ScoutConfig) -> Card | None:
    """Trim long text. Drop cards with almost no text. Returns None when dropped."""
    text = card.text.strip()
    if len(text) < cfg.min_text_chars:
        return None
    return card.model_copy(update={"text": text[: cfg.max_text_chars]})


async def run_source(
    plan: SourcePlan,
    client: ToolClient,
    deduper: Deduper,
    cfg: ScoutConfig,
    sink: list[Card],
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> SourceReport:
    report = SourceReport(source=plan.name)
    for query in plan.queries:
        try:
            outcome = await client.search(plan.name, query, plan.per_query_limit)
        except ToolError as exc:
            report.failures.append(str(exc))  # one bad query must not stop the source
            continue
        report.queries_run += 1
        if outcome.status == "skipped":
            report.skipped_reason = outcome.reason or "skipped by the Tool Layer"
            break
        for raw in outcome.cards:
            report.fetched += 1
            card = prepare(raw, cfg)
            if card is None:
                report.too_short += 1
            elif deduper.is_new(card):
                sink.append(card)
                report.added += 1
            else:
                report.duplicates += 1
        await sleep(plan.pause_seconds)
    return report


async def run_all(
    cfg: ScoutConfig,
    client: ToolClient,
    store: SnapshotStore,
    only: list[str] | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> RunReport:
    existing = store.load()
    deduper = Deduper(existing)
    plans = [p for p in cfg.sources if not only or p.name in only]
    sinks: list[list[Card]] = [[] for _ in plans]
    reports = await asyncio.gather(
        *(
            run_source(plan, client, deduper, cfg, sink, sleep)
            for plan, sink in zip(plans, sinks, strict=True)
        )
    )
    new_cards = [c for sink in sinks for c in sink]
    store.append(new_cards)
    return RunReport(
        sources=list(reports),
        total_added=len(new_cards),
        total_in_snapshot=len(existing) + len(new_cards),
    )
