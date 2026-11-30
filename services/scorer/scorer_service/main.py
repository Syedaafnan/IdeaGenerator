"""FastAPI app of the scoring model service (M10)."""

from __future__ import annotations

import os

from fastapi import FastAPI, HTTPException

from scorer_service.backends import (
    Backend,
    GeminiBackend,
    OpenAICompatBackend,
    ToolsProxyBackend,
)
from scorer_service.scoring import ScoreRequest, ScoreResponse, score


def default_backends() -> tuple[Backend, Backend | None]:
    local = OpenAICompatBackend(
        os.environ.get("MODEL_URL", "http://scorer-model:8080"),
        os.environ.get("MODEL_NAME", "scorer"),
    )
    # Only M5 may reach the internet, so in the cluster the hosted fallback goes through M5.
    # Direct calls with KEY1..KEY3 exist for local development only (ALLOW_DIRECT_HOSTED=1).
    hosted: Backend | None = None
    if os.environ.get("HOSTED_URL"):
        hosted = ToolsProxyBackend(os.environ["HOSTED_URL"])
    elif os.environ.get("ALLOW_DIRECT_HOSTED") == "1":
        keys = [k for k in (os.environ.get(n) for n in ("KEY1", "KEY2", "KEY3")) if k]
        if keys:
            hosted = GeminiBackend(keys, os.environ.get("HOSTED_MODEL", "gemini-3.5-flash-lite"))
    return local, hosted


def create_app(local: Backend | None = None, hosted: Backend | None = None) -> FastAPI:
    if local is None:
        local, hosted = default_backends()
    primary: Backend = local
    app = FastAPI(title="M10 Scoring Model")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready")
    def ready() -> dict[str, str]:
        # Ready when the local model answers, or when the hosted fallback can take over.
        if not primary.ping() and hosted is None:
            raise HTTPException(status_code=503, detail="no model backend reachable")
        return {"status": "ready"}

    @app.post("/score")
    def score_endpoint(body: ScoreRequest) -> ScoreResponse:
        return score(body, primary, hosted)

    return app
