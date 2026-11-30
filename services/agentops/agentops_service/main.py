"""FastAPI app of AgenticOps (M13)."""

from __future__ import annotations

import os

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, PlainTextResponse
from pydantic import BaseModel, Field

from agentops_service import budgets, dashboard, registry, tracing
from agentops_service.db import Db
from agentops_service.drift import DriftReport, DriftRequest, drift_report
from agentops_service.evalharness import CompareReport, EvalItem, EvalReport, compare, evaluate


class EvalRequest(BaseModel):
    items: list[EvalItem] = Field(min_length=1)


class CompareRequest(BaseModel):
    before: list[EvalItem] = Field(min_length=1)
    after: list[EvalItem] = Field(min_length=1)


class ApproveRequest(BaseModel):
    extra_usd: float = Field(gt=0)


class TraceAck(BaseModel):
    stored: bool
    run_id: str
    step_id: str


def create_app(db: Db | None = None) -> FastAPI:
    store = db or Db(os.environ.get("AGENTOPS_DB", "/data/agentops.db"))
    app = FastAPI(title="M13 AgenticOps")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready")
    def ready() -> dict[str, str]:
        if not store.ping():
            raise HTTPException(status_code=503, detail="database not reachable")
        return {"status": "ready"}

    # Traces and replay
    @app.post("/traces")
    def add_trace(entry: tracing.TraceEntry) -> TraceAck:
        stored = tracing.add_trace(store, entry)
        return TraceAck(stored=stored, run_id=entry.run_id, step_id=entry.step_id)

    @app.get("/runs")
    def runs(limit: int = 50) -> list[tracing.RunSummary]:
        return tracing.list_runs(store, min(max(limit, 1), 200))

    @app.get("/runs/{run_id}/trace")
    def trace(run_id: str) -> tracing.Trace:
        found = tracing.get_trace(store, run_id)
        if not found.steps:
            raise HTTPException(status_code=404, detail="run not found")
        return found

    @app.get("/runs/{run_id}/replay", response_class=PlainTextResponse)
    def replay(run_id: str) -> str:
        found = tracing.get_trace(store, run_id)
        if not found.steps:
            raise HTTPException(status_code=404, detail="run not found")
        return "\n".join(tracing.replay_lines(found)) + "\n"

    # Budgets
    @app.put("/runs/{run_id}/budget")
    def set_budget(run_id: str, body: budgets.BudgetSet) -> budgets.BudgetStatus:
        budgets.set_budget(store, run_id, body.limit_usd)
        return budgets.budget_status(store, run_id)

    @app.get("/runs/{run_id}/budget")
    def get_budget(run_id: str) -> budgets.BudgetStatus:
        return budgets.budget_status(store, run_id)

    @app.post("/runs/{run_id}/budget/approve")
    def approve(run_id: str, body: ApproveRequest) -> budgets.BudgetStatus:
        if not budgets.approve_extra(store, run_id, body.extra_usd):
            raise HTTPException(status_code=404, detail="no budget set for this run")
        return budgets.budget_status(store, run_id)

    # Prompt and rubric registry
    @app.put("/registry/{kind}/{name}")
    def publish(kind: registry.Kind, name: str, body: registry.RegistryIn) -> registry.RegistryItem:
        item, _ = registry.publish(store, kind, name, body)
        return item

    @app.get("/registry/{kind}")
    def list_names(kind: registry.Kind) -> list[str]:
        return registry.names(store, kind)

    @app.get("/registry/{kind}/{name}")
    def latest(kind: registry.Kind, name: str, version: int | None = None) -> registry.RegistryItem:
        item = registry.get(store, kind, name, version)
        if item is None:
            raise HTTPException(status_code=404, detail="not found")
        return item

    @app.get("/registry/{kind}/{name}/versions")
    def all_versions(kind: registry.Kind, name: str) -> list[registry.RegistryItem]:
        return registry.versions(store, kind, name)

    # Evaluation and drift
    @app.post("/eval/confusion")
    def confusion(body: EvalRequest) -> EvalReport:
        try:
            return evaluate(body.items)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/eval/compare")
    def compare_runs(body: CompareRequest) -> CompareReport:
        try:
            return compare(body.before, body.after)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/drift")
    def drift(body: DriftRequest) -> DriftReport:
        return drift_report(body)

    # Dashboard
    @app.get("/metrics")
    def metrics() -> dashboard.Metrics:
        return dashboard.collect(store)

    @app.get("/dashboard", response_class=HTMLResponse)
    def page() -> str:
        return dashboard.render(dashboard.collect(store))

    return app
