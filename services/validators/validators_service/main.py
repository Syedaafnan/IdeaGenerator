"""FastAPI app of the validation agents (M9)."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException

from validators_service.agents import ValidateRequest, ValidationBundle, validate
from validators_service.clients import KBClient, ScorerClient, TraceClient


def create_app(transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    kb_url = os.environ.get("KB_URL", "http://kb:8000")
    scorer_url = os.environ.get("SCORER_URL", "http://scorer:8000")
    agentops_url = os.environ.get("AGENTOPS_URL")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        client = httpx.AsyncClient(transport=transport, timeout=60.0)
        app.state.http = client
        app.state.kb = KBClient(client, kb_url)
        app.state.scorer = ScorerClient(client, scorer_url)
        app.state.traces = TraceClient(client, agentops_url)
        yield
        await client.aclose()

    app = FastAPI(title="M9 Validation agents", lifespan=lifespan)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready")
    async def ready() -> dict[str, str]:
        # Ready only when the knowledge base and the scorer answer (a 4xx still means reachable).
        down: list[str] = []
        for name, url in (("kb", kb_url), ("scorer", scorer_url)):
            try:
                resp = await app.state.http.get(f"{url.rstrip('/')}/health", timeout=3.0)
                if resp.status_code >= 500:
                    down.append(name)
            except httpx.HTTPError:
                down.append(name)
        if down:
            raise HTTPException(status_code=503, detail=f"not reachable: {', '.join(down)}")
        return {"status": "ready"}

    @app.post("/validate")
    async def validate_endpoint(body: ValidateRequest) -> ValidationBundle:
        return await validate(body, app.state.kb, app.state.scorer, app.state.traces)

    return app
