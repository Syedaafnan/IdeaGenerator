"""Traces: every step of every run, with its input and output so a run can be replayed."""

from __future__ import annotations

import json
from typing import Any

from idea_schemas import TraceRecord
from pydantic import BaseModel, Field

from agentops_service.db import Db


class TraceEntry(TraceRecord):
    """A TraceRecord plus the full input and output of the step, for replay."""

    input: dict[str, Any] | None = None
    output: dict[str, Any] | None = None


class RunSummary(BaseModel):
    run_id: str
    steps: int
    agents: list[str]
    cost_usd: float
    latency_ms: int
    errors: int
    started_at: str
    ended_at: str


class Trace(BaseModel):
    run_id: str
    steps: list[TraceEntry] = Field(default_factory=list)


def add_trace(db: Db, entry: TraceEntry) -> bool:
    """Store one step. Returns False when this (run, step) was already stored."""
    with db.tx() as c:
        cur = c.execute(
            "INSERT OR IGNORE INTO traces (run_id, step_id, started_at, agent, kind, cost_usd, "
            "latency_ms, error, body) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                entry.run_id,
                entry.step_id,
                entry.started_at.isoformat(),
                entry.agent,
                entry.kind,
                entry.cost_usd,
                entry.latency_ms,
                entry.error,
                entry.model_dump_json(),
            ),
        )
        return cur.rowcount == 1


def get_trace(db: Db, run_id: str) -> Trace:
    rows = db.query("SELECT body FROM traces WHERE run_id = ? ORDER BY started_at, id", (run_id,))
    return Trace(
        run_id=run_id, steps=[TraceEntry.model_validate(json.loads(r["body"])) for r in rows]
    )


def list_runs(db: Db, limit: int = 50) -> list[RunSummary]:
    rows = db.query(
        "SELECT run_id, COUNT(*) AS steps, group_concat(DISTINCT agent) AS agents, "
        "SUM(cost_usd) AS cost, SUM(latency_ms) AS latency, "
        "SUM(CASE WHEN error IS NULL THEN 0 ELSE 1 END) AS errors, "
        "MIN(started_at) AS first, MAX(started_at) AS last "
        "FROM traces GROUP BY run_id ORDER BY first DESC LIMIT ?",
        (limit,),
    )
    return [
        RunSummary(
            run_id=r["run_id"],
            steps=r["steps"],
            agents=sorted((r["agents"] or "").split(",")),
            cost_usd=round(r["cost"] or 0.0, 6),
            latency_ms=r["latency"] or 0,
            errors=r["errors"],
            started_at=r["first"],
            ended_at=r["last"],
        )
        for r in rows
    ]


def replay_lines(trace: Trace) -> list[str]:
    """Human readable replay of a run, one line per step, in order."""
    lines = [f"run {trace.run_id}: {len(trace.steps)} steps"]
    for i, s in enumerate(trace.steps, start=1):
        status = f"ERROR {s.error}" if s.error else "ok"
        parent = f" (after {s.parent_step_id})" if s.parent_step_id else ""
        lines.append(
            f"{i:>3}. {s.started_at.isoformat()} {s.agent}/{s.kind} {s.step_id}{parent} "
            f"{s.latency_ms}ms ${s.cost_usd:.4f} {status}"
        )
        if s.output_summary:
            lines.append(f"       -> {s.output_summary}")
        if s.evidence_ids:
            lines.append(f"       evidence: {', '.join(s.evidence_ids)}")
    return lines
