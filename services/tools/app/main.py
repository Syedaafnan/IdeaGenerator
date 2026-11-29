"""FastAPI app of the Tool Layer (M5)."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.cache import build_cache
from app.config import Settings, load_settings
from app.connectors import build_registry
from app.connectors.base import Cleaner, Connector
from app.errors import FetchError
from app.fetcher import Fetcher
from app.llm import ChatReply, ChatRequest, LLMClient, LLMError, LLMSettings
from app.models import (
    FetchRequest,
    FetchResponse,
    SearchRequest,
    SearchResponse,
    SourceInfo,
    SourcesResponse,
)
from app.sanitiser import sanitise, wrap_untrusted

logger = logging.getLogger("tools")


def create_app(
    fetcher: Fetcher | None = None,
    settings: Settings | None = None,
    connectors: dict[str, Connector] | None = None,
    llm: LLMClient | None = None,
) -> FastAPI:
    """Build the app. Tests inject a fetcher that uses a mock transport."""
    registry = connectors if connectors is not None else build_registry()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        owned: tuple[httpx.AsyncClient, Fetcher] | None = None
        llm_http: httpx.AsyncClient | None = None
        if app.state.llm is None:
            llm_http = httpx.AsyncClient(follow_redirects=False)
            app.state.llm = LLMClient(llm_http, LLMSettings.from_env())
        if app.state.fetcher is None:
            cfg = settings or load_settings()
            client = httpx.AsyncClient(follow_redirects=False)
            app.state.fetcher = Fetcher(cfg, client, await build_cache(cfg.redis_url))
            owned = (client, app.state.fetcher)
        try:
            yield
        finally:
            if llm_http is not None:
                await llm_http.aclose()
                app.state.llm = None
            if owned is not None:
                await owned[0].aclose()
                await owned[1].cache.close()
                app.state.fetcher = None

    app = FastAPI(title="Idea Generator Tool Layer (M5)", version="1.0.0", lifespan=lifespan)
    app.state.fetcher = fetcher
    app.state.llm = llm

    def get_fetcher() -> Fetcher:
        current: Fetcher | None = app.state.fetcher
        if current is None:
            raise FetchError("not_ready", "The tool layer is starting.", 503)
        return current

    @app.exception_handler(LLMError)
    async def llm_error_handler(_: Request, exc: LLMError) -> JSONResponse:
        body = {"detail": exc.message, "error": {"code": "llm_error", "message": exc.message}}
        return JSONResponse(body, status_code=exc.status_code, headers=exc.headers)

    @app.exception_handler(FetchError)
    async def fetch_error_handler(_: Request, exc: FetchError) -> JSONResponse:
        return JSONResponse(exc.to_body(), status_code=exc.status_code, headers=exc.headers)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready")
    async def ready() -> JSONResponse:
        current: Fetcher | None = app.state.fetcher
        if current is None:
            return JSONResponse({"status": "starting"}, status_code=503)
        return JSONResponse(
            {
                "status": "ready",
                "cache": current.cache.name,
                "allow_list_size": len(current.settings.allow_list),
            }
        )

    @app.post("/fetch", response_model=FetchResponse)
    async def fetch(body: FetchRequest) -> FetchResponse:
        raw = await get_fetcher().request(body.url)
        result = sanitise(raw.text, raw.content_type)
        source = body.source or "web"
        return FetchResponse(
            url=raw.url,
            source=body.source,
            http_status=raw.status,
            content_type=raw.content_type,
            from_cache=raw.from_cache,
            empty=not result.text.strip(),
            envelope=wrap_untrusted(result.text, source, raw.url),
            removed=result.removed,
            injection_suspected=result.injection_suspected,
        )

    @app.post("/llm/chat", response_model=ChatReply)
    async def llm_chat(body: ChatRequest) -> ChatReply:
        """Hosted model proxy: the only way for another module to reach a hosted model."""
        client: LLMClient | None = app.state.llm
        if client is None:
            raise LLMError(503, "The tool layer is starting.")
        return await client.chat(body)

    @app.get("/sources", response_model=SourcesResponse)
    async def sources() -> SourcesResponse:
        return SourcesResponse(
            sources=[
                SourceInfo(
                    name=c.name,
                    platform=c.platform,
                    available=c.unavailable_reason() is None,
                    reason=c.unavailable_reason(),
                    domains=list(c.domains),
                )
                for c in registry.values()
            ]
        )

    @app.post("/search", response_model=SearchResponse)
    async def search(body: SearchRequest) -> SearchResponse:
        connector = registry.get(body.source.lower())
        if connector is None:
            raise FetchError(
                "unknown_source",
                f"Unknown source '{body.source}'. Known: {', '.join(sorted(registry))}.",
                404,
            )
        reason = connector.unavailable_reason()
        if reason is not None:
            return SearchResponse(
                source=connector.name,
                query=body.query,
                status="skipped",
                reason=reason,
                count=0,
                cards=[],
            )
        clean = Cleaner()
        cards = await connector.search(get_fetcher(), body.query, body.limit, clean)
        return SearchResponse(
            source=connector.name,
            query=body.query,
            status="ok" if cards else "empty",
            count=len(cards),
            cards=cards,
            removed=clean.removed,
            injection_suspected=clean.suspected,
        )

    return app


app = create_app()
