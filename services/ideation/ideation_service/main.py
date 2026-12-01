"""FastAPI app of the Idea Generator agents (M8)."""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI, HTTPException

from ideation_service.clients import (
    AnalystClient,
    Critic,
    CriticClient,
    DependencyError,
    GapSource,
    KbClient,
    Retriever,
)
from ideation_service.debate import IdeaGenerator
from ideation_service.models import DiscoverRequest, DiscoverResponse, IdeationConfig

DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / "config" / "ideation.json"


def load_config(path: str | Path | None = None) -> IdeationConfig:
    target = Path(path or os.environ.get("IDEATION_CONFIG") or DEFAULT_CONFIG)
    return IdeationConfig.model_validate_json(target.read_text(encoding="utf-8"))


def _url(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"{name} is required")
    return value


def create_app(
    gap_source: GapSource | None = None,
    retriever: Retriever | None = None,
    critic: Critic | None = None,
    cfg: IdeationConfig | None = None,
) -> FastAPI:
    cfg = cfg or load_config()
    gap_source = gap_source or AnalystClient(_url("ANALYST_URL"))
    retriever = retriever or KbClient(_url("KB_URL"))
    critic = critic or CriticClient(_url("CRITIC_URL"))
    generator = IdeaGenerator(gap_source, retriever, critic, cfg)
    app = FastAPI(title="M8 Idea Generator")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready")
    def ready() -> dict[str, str]:
        down = [
            name
            for name, dep in (
                ("analyst", gap_source),
                ("knowledge base", retriever),
                ("critic", critic),
            )
            if not dep.ping()
        ]
        if down:
            raise HTTPException(status_code=503, detail=f"not reachable: {', '.join(down)}")
        return {"status": "ready"}

    @app.get("/config")
    def config() -> IdeationConfig:
        return cfg

    @app.post("/discover")
    def discover(body: DiscoverRequest) -> DiscoverResponse:
        try:
            return generator.discover(body)
        except DependencyError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    return app
