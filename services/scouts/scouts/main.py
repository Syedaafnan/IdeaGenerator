"""On-demand API for the scouts. Scheduled runs use the CLI from a CronJob."""

from __future__ import annotations

import os

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from scouts.client import ToolClient
from scouts.config import ScoutConfig, load_config
from scouts.runner import RunReport, run_all
from scouts.store import SnapshotStore


class RunRequest(BaseModel):
    sources: list[str] | None = None


def create_app(
    cfg: ScoutConfig | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    config = cfg or load_config()
    snapshot = SnapshotStore(os.environ.get("SNAPSHOT_PATH", "/data/cards.jsonl"))
    app = FastAPI(title="M4 Scouts")
    last: dict[str, RunReport] = {}

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready")
    def ready() -> dict[str, str]:
        return {"status": "ready"}

    @app.get("/sources")
    def sources() -> list[dict[str, object]]:
        return [{"name": s.name, "queries": len(s.queries)} for s in config.sources]

    @app.post("/run")
    async def run(body: RunRequest) -> RunReport:
        known = {s.name for s in config.sources}
        unknown = set(body.sources or []) - known
        if unknown:
            raise HTTPException(status_code=400, detail=f"unknown sources: {sorted(unknown)}")
        async with httpx.AsyncClient(transport=transport) as http:
            client = ToolClient(
                http,
                config.tools_url,
                max_retries=config.max_retries,
                backoff_seconds=config.backoff_seconds,
            )
            report = await run_all(config, client, snapshot, body.sources)
        last["report"] = report
        return report

    @app.get("/status")
    def status() -> dict[str, object]:
        report = last.get("report")
        return {"has_run": report is not None, "last": report.model_dump() if report else None}

    return app
