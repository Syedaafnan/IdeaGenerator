"""HTTP face of the Verdict Engine (M11)."""

from __future__ import annotations

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import JSONResponse
from idea_schemas import VerdictConfig, VerdictRequest, VerdictResult, WhatIf

from . import engine
from .config import ConfigError, get_config

app = FastAPI(title="Verdict Engine (M11)", version="1.0.0")


def _run(request: VerdictRequest, cfg: VerdictConfig) -> VerdictResult:
    try:
        return engine.evaluate(request, cfg)
    except engine.ConfigMismatch as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except engine.EngineError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/verdict", response_model=VerdictResult)
def post_verdict(
    request: VerdictRequest, cfg: VerdictConfig = Depends(get_config)
) -> VerdictResult:
    return _run(request, cfg)


@app.post("/whatif", response_model=WhatIf | None)
def post_whatif(request: VerdictRequest, cfg: VerdictConfig = Depends(get_config)) -> WhatIf | None:
    return _run(request, cfg).what_if


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ready")
def ready() -> JSONResponse:
    try:
        cfg = get_config()
    except ConfigError as exc:
        return JSONResponse(status_code=503, content={"status": "not ready", "detail": str(exc)})
    return JSONResponse(content={"status": "ready", "config_version": cfg.version})
