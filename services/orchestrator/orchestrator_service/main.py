"""FastAPI app of the orchestrator (M3). Runs execute in the background, progress is polled."""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from orchestrator_service.machine import Caller, Run, State
from orchestrator_service.workflows import DiscoverIn, Orchestrator, Urls, ValidateIn


class ApproveIn(BaseModel):
    extra_usd: float = Field(gt=0)


class Accepted(BaseModel):
    run_id: str
    state: State


def urls_from_env() -> Urls:
    env = os.environ.get
    return Urls(
        critic=env("CRITIC_URL", "http://critic:8000"),
        validators=env("VALIDATORS_URL", "http://validators:8000"),
        verdict=env("VERDICT_URL", "http://verdict:8000"),
        profile=env("PROFILE_URL", "http://profile:8000"),
        agentops=env("AGENTOPS_URL") or None,
        ideation=env("IDEATION_URL", "http://ideation:8000"),
    )


def create_app(
    transport: httpx.AsyncBaseTransport | None = None, urls: Urls | None = None
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        client = httpx.AsyncClient(transport=transport, timeout=30.0)
        app.state.http = client
        app.state.orch = Orchestrator(Caller(client, backoff=0.2), urls or urls_from_env())
        app.state.tasks = set()
        yield
        await client.aclose()

    app = FastAPI(title="M3 Orchestrator", lifespan=lifespan)

    def start(coro_factory) -> None:  # type: ignore[no-untyped-def]
        task = asyncio.create_task(coro_factory())
        app.state.tasks.add(task)
        task.add_done_callback(app.state.tasks.discard)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready")
    async def ready() -> dict[str, str]:
        # Ready only when the critic and the verdict engine answer (a 4xx still means reachable).
        orch: Orchestrator = app.state.orch
        down: list[str] = []
        for name, url in (("critic", orch.urls.critic), ("verdict", orch.urls.verdict)):
            try:
                resp = await app.state.http.get(f"{url.rstrip('/')}/health", timeout=3.0)
                if resp.status_code >= 500:
                    down.append(name)
            except httpx.HTTPError:
                down.append(name)
        if down:
            raise HTTPException(status_code=503, detail=f"not reachable: {', '.join(down)}")
        return {"status": "ready"}

    @app.post("/runs/validate", status_code=202)
    async def validate(body: ValidateIn, wait: bool = False) -> Run | Accepted:
        orch: Orchestrator = app.state.orch
        run = orch.new_run("validate")
        if wait:
            return await orch.validate(body, run)
        start(lambda: orch.validate(body, run))
        return Accepted(run_id=run.run_id, state=run.state)

    @app.post("/runs/discover", status_code=202)
    async def discover(body: DiscoverIn, wait: bool = False) -> Run | Accepted:
        orch: Orchestrator = app.state.orch
        run = orch.new_run("discover")
        if wait:
            return await orch.discover(body, run)
        start(lambda: orch.discover(body, run))
        return Accepted(run_id=run.run_id, state=run.state)

    @app.get("/runs/{run_id}")
    def get_run(run_id: str) -> Run:
        run: Run | None = app.state.orch.runs.get(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="run not found")
        return run

    @app.get("/runs")
    def list_runs() -> list[Run]:
        return sorted(app.state.orch.runs.values(), key=lambda r: r.created_at, reverse=True)[:50]

    @app.post("/runs/{run_id}/approve")
    async def approve(run_id: str, body: ApproveIn) -> Run:
        orch: Orchestrator = app.state.orch
        if run_id not in orch.runs:
            raise HTTPException(status_code=404, detail="run not found")
        try:
            req = await orch.prepare_approval(run_id, body.extra_usd)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        run = orch.runs[run_id]
        start(lambda: orch.validate(req, run, resume=True))  # continues in the background
        return run

    return app
