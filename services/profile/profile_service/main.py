"""Application factory. Run it with uvicorn using the app_factory function."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from profile_service import __version__
from profile_service.api.routes import router
from profile_service.cache import CacheBackend, VerdictCache, build_backend
from profile_service.config import Settings
from profile_service.db import Base, make_engine, make_session_factory
from profile_service.errors import AppError
from profile_service.security import PasswordService, TokenService


def create_app(
    settings: Settings | None = None,
    *,
    cache_backend: CacheBackend | None = None,
    create_tables: bool = False,
) -> FastAPI:
    """Build the app. Tables come from Alembic in real runs; create_tables is for tests."""
    cfg = settings or Settings.from_env()
    engine = make_engine(cfg.database_url)
    if create_tables:
        Base.metadata.create_all(engine)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        engine.dispose()

    app = FastAPI(title="M2 Profile, Session and Cache", version=__version__, lifespan=lifespan)
    app.state.settings = cfg
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)
    app.state.passwords = PasswordService()
    app.state.tokens = TokenService(cfg.jwt_secret, cfg.jwt_ttl_minutes)
    app.state.cache = VerdictCache(
        cache_backend or build_backend(cfg.redis_url), cfg.cache_ttl_seconds
    )

    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        headers = {"WWW-Authenticate": "Bearer"} if exc.status_code == 401 else None
        return JSONResponse(
            status_code=exc.status_code, content={"detail": exc.detail}, headers=headers
        )

    app.include_router(router)
    return app


def app_factory() -> FastAPI:
    """Entry point for the uvicorn factory mode, so importing this module never needs env vars."""
    return create_app()
