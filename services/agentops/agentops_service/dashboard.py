"""Server rendered dashboard. No scripts, no external files: it works offline in the demo."""

from __future__ import annotations

from html import escape

from pydantic import BaseModel

from agentops_service.db import Db
from agentops_service.tracing import RunSummary, list_runs


class AgentStats(BaseModel):
    agent: str
    steps: int
    cost_usd: float
    avg_latency_ms: float
    errors: int


class Totals(BaseModel):
    runs: int
    steps: int
    cost_usd: float
    errors: int
    avg_latency_ms: float


class Metrics(BaseModel):
    totals: Totals
    agents: list[AgentStats]
    runs: list[RunSummary]


def collect(db: Db, run_limit: int = 20) -> Metrics:
    t = db.query(
        "SELECT COUNT(DISTINCT run_id) AS runs, COUNT(*) AS steps, COALESCE(SUM(cost_usd), 0) AS cost, "
        "COALESCE(SUM(CASE WHEN error IS NULL THEN 0 ELSE 1 END), 0) AS errors, "
        "COALESCE(AVG(latency_ms), 0) AS lat FROM traces"
    )[0]
    agents = db.query(
        "SELECT agent, COUNT(*) AS steps, SUM(cost_usd) AS cost, AVG(latency_ms) AS lat, "
        "SUM(CASE WHEN error IS NULL THEN 0 ELSE 1 END) AS errors FROM traces "
        "GROUP BY agent ORDER BY steps DESC"
    )
    return Metrics(
        totals=Totals(
            runs=t["runs"],
            steps=t["steps"],
            cost_usd=round(t["cost"], 6),
            errors=t["errors"],
            avg_latency_ms=round(t["lat"], 1),
        ),
        agents=[
            AgentStats(
                agent=a["agent"],
                steps=a["steps"],
                cost_usd=round(a["cost"] or 0.0, 6),
                avg_latency_ms=round(a["lat"] or 0.0, 1),
                errors=a["errors"],
            )
            for a in agents
        ],
        runs=list_runs(db, run_limit),
    )


def render(m: Metrics) -> str:
    def row(cells: list[str]) -> str:
        return "<tr>" + "".join(f"<td>{escape(c)}</td>" for c in cells) + "</tr>"

    agent_rows = "".join(
        row(
            [
                a.agent,
                str(a.steps),
                f"${a.cost_usd:.4f}",
                f"{a.avg_latency_ms:.0f} ms",
                str(a.errors),
            ]
        )
        for a in m.agents
    )
    run_rows = "".join(
        "<tr>"
        f'<td><a href="/runs/{escape(r.run_id)}/replay">{escape(r.run_id)}</a></td>'
        f"<td>{r.steps}</td><td>{escape(', '.join(r.agents))}</td>"
        f"<td>${r.cost_usd:.4f}</td><td>{r.latency_ms} ms</td><td>{r.errors}</td></tr>"
        for r in m.runs
    )
    t = m.totals
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>AgenticOps dashboard</title>
<style>
body{{font-family:system-ui,sans-serif;margin:2rem;background:#fafafa;color:#1a1a1a}}
.cards{{display:flex;gap:1rem;flex-wrap:wrap;margin-bottom:2rem}}
.card{{background:#fff;border:1px solid #ddd;border-radius:8px;padding:1rem 1.5rem}}
.card b{{display:block;font-size:1.6rem}}
table{{border-collapse:collapse;width:100%;background:#fff;margin-bottom:2rem}}
th,td{{border:1px solid #ddd;padding:.4rem .7rem;text-align:left}}
th{{background:#f0f0f0}}
</style></head><body>
<h1>AgenticOps dashboard</h1>
<div class="cards">
<div class="card"><b>{t.runs}</b>runs</div>
<div class="card"><b>{t.steps}</b>steps</div>
<div class="card"><b>${t.cost_usd:.4f}</b>total spend</div>
<div class="card"><b>{t.avg_latency_ms:.0f} ms</b>average step latency</div>
<div class="card"><b>{t.errors}</b>errors</div>
</div>
<h2>Agents</h2>
<table><tr><th>Agent</th><th>Steps</th><th>Spend</th><th>Avg latency</th><th>Errors</th></tr>{agent_rows}</table>
<h2>Recent runs</h2>
<table><tr><th>Run (click to replay)</th><th>Steps</th><th>Agents</th><th>Spend</th><th>Latency</th><th>Errors</th></tr>{run_rows}</table>
</body></html>"""
