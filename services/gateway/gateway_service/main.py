"""FastAPI app of the Gateway (M1): auth, rate limits, validation, runs, SSE and metrics."""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import secrets
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse
from pydantic import BaseModel

from gateway_service.config import Settings
from gateway_service.metrics import Metrics
from gateway_service.models import (
    AnswersIn,
    ApprovalIn,
    ChallengeIn,
    DiscoverIn,
    IdeaSaveIn,
    LoginIn,
    ProfileIn,
    RecordIn,
    SignupIn,
    ValidateIn,
    WhatIfIn,
    dump,
)
from gateway_service.orchestrator import (
    DirectDiscover,
    HttpOrchestrator,
    NotSupportedError,
    Orchestrator,
    RunNotFoundError,
)
from gateway_service.ratelimit import RateLimiter
from gateway_service.upstream import Upstream, UpstreamError

log = logging.getLogger("gateway")
VERSION = "gateway@v1"
ID = r"^[A-Za-z0-9._-]{1,64}$"


class User(BaseModel):
    user_id: str
    token: str


def _sub(token: str) -> str | None:
    """The user id inside the token. The profile service has already verified the token."""
    try:
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        sub = claims.get("sub")
    except (IndexError, ValueError, AttributeError):
        return None
    return sub if isinstance(sub, str) and sub else None


def _bearer(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    return token.strip() if scheme.lower() == "bearer" and token.strip() else None


def current_user(request: Request) -> User:
    """FastAPI dependency. The check itself lives in create_app (it needs that app's clients)."""
    user: User = request.app.state.authenticate(request)
    return user


Auth = Annotated[User, Depends(current_user)]


def create_app(
    settings: Settings,
    profile: Upstream | None = None,
    orchestrator: Orchestrator | None = None,
    ready_checks: list[tuple[str, Callable[[], bool]]] | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> FastAPI:
    profile = profile or Upstream("profile", settings.profile_url, settings.upstream_timeout)
    ideation: Upstream | None = None
    if orchestrator is None:
        if settings.orchestrator_url:
            secret = settings.run_id_secret
            if not secret:
                log.warning(
                    "RUN_ID_SECRET is not set: a random one is used, run ids only work here"
                )
                secret = secrets.token_hex(16)
            http = HttpOrchestrator(
                settings.orchestrator_url,
                secret,
                settings.upstream_timeout,
                settings.poll_seconds,
                settings.approval_extra_usd,
            )
            orchestrator = http
            checks = [("profile", profile.ping), ("orchestrator", http.up.ping)]
        else:
            if not settings.ideation_url:
                raise RuntimeError("IDEATION_URL or ORCHESTRATOR_URL is required")
            ideation = Upstream("ideation", settings.ideation_url, settings.upstream_timeout)
            orchestrator = DirectDiscover(ideation, settings.discover_timeout)
            checks = [("profile", profile.ping), ("ideation", ideation.ping)]
    else:
        checks = [("profile", profile.ping)]
    checks = ready_checks if ready_checks is not None else checks

    metrics = Metrics()
    limiter = RateLimiter(settings.rate_limit_per_minute, clock=clock)
    auth_limiter = RateLimiter(settings.auth_rate_limit_per_minute, clock=clock)
    token_cache: dict[str, tuple[float, str]] = {}
    cache_lock = threading.Lock()

    app = FastAPI(title="M1 Gateway")
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["GET", "POST", "PUT"],
            allow_headers=["authorization", "content-type"],
        )

    def client_ip(request: Request) -> str:
        return request.client.host if request.client else "unknown"

    @app.middleware("http")
    async def edge(request: Request, call_next: Callable[[Request], Any]) -> Response:
        started = time.perf_counter()
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        path = request.url.path
        length = request.headers.get("content-length", "")
        response: Response
        if length.isdigit() and int(length) > settings.max_body_bytes:
            response = JSONResponse({"detail": "request body too large"}, status_code=413)
        else:
            response = await _limited(request, path, call_next)
        route = request.scope.get("route")
        metrics.observe(
            request.method,
            getattr(route, "path", "unmatched"),
            response.status_code,
            time.perf_counter() - started,
        )
        response.headers["X-Request-ID"] = request_id
        return response

    async def _limited(
        request: Request, path: str, call_next: Callable[[Request], Any]
    ) -> Response:
        if path.startswith("/api/"):
            token = _bearer(request)
            if path.startswith("/api/auth/"):
                scope, key, active = "auth", f"ip:{client_ip(request)}", auth_limiter
            elif token:
                scope, key, active = (
                    "user",
                    "tok:" + hashlib.sha256(token.encode()).hexdigest()[:16],
                    limiter,
                )
            else:
                scope, key, active = "anonymous", f"ip:{client_ip(request)}", limiter
            allowed, wait = active.check(key)
            if not allowed:
                metrics.inc("gateway_rate_limited", scope=scope)
                return JSONResponse(
                    {"detail": "too many requests, slow down"},
                    status_code=429,
                    headers={"Retry-After": str(wait)},
                )
        metrics.in_flight += 1
        try:
            result: Response = await call_next(request)
            return result
        finally:
            metrics.in_flight -= 1

    @app.exception_handler(UpstreamError)
    def upstream_failed(_: Request, exc: UpstreamError) -> JSONResponse:
        metrics.inc("gateway_upstream_errors", upstream=exc.name)
        log.warning("upstream failure: %s", exc)
        if 400 <= exc.status < 500:  # a refusal with a reason the student can act on
            return JSONResponse({"detail": exc.detail}, status_code=exc.status)
        return JSONResponse({"detail": f"{exc.name} service unavailable"}, status_code=exc.status)

    @app.exception_handler(RunNotFoundError)
    def run_missing(_: Request, __: RunNotFoundError) -> JSONResponse:
        return JSONResponse({"detail": "run not found"}, status_code=404)

    @app.exception_handler(NotSupportedError)
    def not_supported(_: Request, exc: NotSupportedError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=501)

    def authed(request: Request) -> User:
        token = _bearer(request)
        if not token:
            raise HTTPException(status_code=401, detail="log in first")
        digest = hashlib.sha256(token.encode()).hexdigest()
        now = clock()
        with cache_lock:
            hit = token_cache.get(digest)
        if hit and hit[0] > now:
            return User(user_id=hit[1], token=token)
        status, body = profile.request("GET", "/history", params={"limit": 1}, token=token)
        if status in (401, 403):
            raise HTTPException(status_code=401, detail="log in again")
        if status >= 400:
            raise HTTPException(status_code=status, detail=body)
        user_id = _sub(token)
        if user_id is None:
            raise HTTPException(status_code=401, detail="log in again")
        with cache_lock:
            if len(token_cache) > 5000:
                token_cache.clear()
            token_cache[digest] = (now + settings.token_cache_seconds, user_id)
        return User(user_id=user_id, token=token)

    app.state.authenticate = authed

    def relay(result: tuple[int, Any]) -> JSONResponse:
        status, body = result
        return JSONResponse(body, status_code=status)

    # ---------- ops ----------
    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready")
    def ready() -> dict[str, str]:
        down = [name for name, check in checks if not check()]
        if down:
            raise HTTPException(status_code=503, detail=f"not reachable: {', '.join(down)}")
        return {"status": "ready"}

    @app.get("/metrics")
    def metrics_text() -> PlainTextResponse:
        return PlainTextResponse(metrics.render(), media_type="text/plain; version=0.0.4")

    @app.get("/api/config")
    def public_config() -> dict[str, Any]:
        return {
            "version": VERSION,
            "mode": settings.mode,
            "validate_available": settings.mode == "orchestrator",
            "rate_limit_per_minute": settings.rate_limit_per_minute,
        }

    # ---------- auth, profile, ideas, history, compare (forwarded to M2) ----------
    @app.post("/api/auth/signup", status_code=201)
    def signup(body: SignupIn) -> JSONResponse:
        return relay(profile.request("POST", "/auth/signup", json=dump(body)))

    @app.post("/api/auth/login")
    def login(body: LoginIn) -> JSONResponse:
        return relay(profile.request("POST", "/auth/login", json=dump(body)))

    @app.get("/api/profile")
    def get_profile(user: Auth, version: Annotated[int | None, Query(ge=1)] = None) -> JSONResponse:
        params = {"version": version} if version else None
        return relay(profile.request("GET", "/profile", token=user.token, params=params))

    @app.put("/api/profile")
    def put_profile(user: Auth, body: ProfileIn) -> JSONResponse:
        return relay(profile.request("PUT", "/profile", token=user.token, json=dump(body)))

    @app.get("/api/ideas")
    def list_ideas(user: Auth) -> JSONResponse:
        return relay(profile.request("GET", "/ideas", token=user.token))

    @app.post("/api/ideas", status_code=201)
    def save_idea(user: Auth, body: IdeaSaveIn) -> JSONResponse:
        return relay(profile.request("POST", "/ideas", token=user.token, json=dump(body)))

    @app.get("/api/ideas/{idea_id}/versions")
    def idea_versions(user: Auth, idea_id: str) -> JSONResponse:
        _require_id(idea_id)
        return relay(profile.request("GET", f"/ideas/{idea_id}/versions", token=user.token))

    @app.get("/api/history")
    def history(
        user: Auth,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
    ) -> JSONResponse:
        params = {"limit": limit, "offset": offset}
        return relay(profile.request("GET", "/history", token=user.token, params=params))

    @app.get("/api/compare")
    def compare(
        user: Auth,
        a: Annotated[str, Query(pattern=ID)],
        b: Annotated[str, Query(pattern=ID)],
    ) -> JSONResponse:
        return relay(profile.request("GET", "/compare", token=user.token, params={"a": a, "b": b}))

    # ---------- runs (M3, or direct Discover until M3 exists) ----------
    def start_run(kind: str, user: User, payload: dict[str, Any]) -> JSONResponse:
        status, saved = profile.request("GET", "/profile", token=user.token)
        if status == 404:
            raise HTTPException(status_code=409, detail="save a profile before starting a run")
        if status >= 400:
            raise HTTPException(status_code=status, detail=saved)
        started = orchestrator.start(kind, user.user_id, user.token, saved, payload)
        metrics.inc("gateway_runs_started", kind=kind)
        return JSONResponse(started, status_code=202)

    @app.post("/api/runs/discover", status_code=202)
    def run_discover(user: Auth, body: DiscoverIn) -> JSONResponse:
        return start_run("discover", user, dump(body))

    @app.post("/api/runs/validate", status_code=202)
    def run_validate(user: Auth, body: ValidateIn) -> JSONResponse:
        return start_run("validate", user, dump(body))

    @app.get("/api/runs/{run_id}")
    def get_run(user: Auth, run_id: str) -> dict[str, Any]:
        _require_id(run_id)
        return orchestrator.get(run_id, user.user_id)

    @app.get("/api/runs/{run_id}/events")
    def run_events(user: Auth, run_id: str) -> StreamingResponse:
        _require_id(run_id)
        orchestrator.get(run_id, user.user_id)  # 404 before streaming

        def stream() -> Iterator[str]:
            try:
                for event in orchestrator.events(run_id, user.user_id):
                    if event is None:
                        yield ": keepalive\n\n"
                        continue
                    kind = str(event.get("type", "message"))
                    yield f"id: {event.get('seq', 0)}\nevent: {kind}\ndata: {json.dumps(event)}\n\n"
            except (UpstreamError, RunNotFoundError) as exc:
                metrics.inc("gateway_stream_errors")
                lost = {"type": "error", "data": {"detail": f"progress stream lost: {exc}"}}
                yield f"event: error\ndata: {json.dumps(lost)}\n\n"

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    def act(name: str, user: User, run_id: str, body: BaseModel) -> dict[str, Any]:
        _require_id(run_id)
        return orchestrator.action(run_id, user.user_id, name, dump(body))

    @app.post("/api/runs/{run_id}/approval")
    def approval(user: Auth, run_id: str, body: ApprovalIn) -> dict[str, Any]:
        return act("approval", user, run_id, body)

    @app.post("/api/runs/{run_id}/answers")
    def answers(user: Auth, run_id: str, body: AnswersIn) -> dict[str, Any]:
        return act("answers", user, run_id, body)

    @app.post("/api/runs/{run_id}/challenge", status_code=202)
    def challenge(user: Auth, run_id: str, body: ChallengeIn) -> JSONResponse:
        """Re-validate the idea with the student's objection. Returns the id of the new run."""
        _require_id(run_id)
        orchestrator.get(run_id, user.user_id)  # the student must own the run being challenged
        payload = {
            "idea": dump(body.idea),
            "idea_id": body.idea_id,
            "objections": [
                {
                    "dimension": body.dimension.value,
                    "text": body.claim,
                    "evidence_ids": body.evidence_ids,
                }
            ],
        }
        return start_run("validate", user, payload)

    @app.post("/api/runs/{run_id}/record", status_code=201)
    def record_run(user: Auth, run_id: str, body: RecordIn) -> JSONResponse:
        """Save a finished validation to the student's history.

        Reads the verdict and the six scores from the orchestrator (the client sends only the
        idea), saves the idea as a new version WITH its scores (so Compare has numbers), and adds
        a run to the history in M2. Call it once per finished run: the gateway keeps no state, so a
        second call adds a second history row and a second idea version.
        """
        _require_id(run_id)
        run = orchestrator.get(run_id, user.user_id)  # 404 for a run that is not the student's
        result = run.get("result") or {}
        verdict = result.get("verdict")
        if (
            run.get("status") != "done"
            or not isinstance(verdict, dict)
            or not verdict.get("verdict")
        ):
            raise HTTPException(
                status_code=409, detail="only a finished validation with a verdict can be recorded"
            )
        idea = {**dump(body.idea), "idea_id": body.idea_id, "scores": result.get("scores") or []}
        saved_status, saved = profile.request("POST", "/ideas", token=user.token, json=idea)
        if saved_status >= 400:
            return relay((saved_status, saved))
        row = {
            "mode": "validate",
            "idea_id": saved["idea_id"],
            "rubric_version": str(verdict.get("rubric_version") or "unknown"),
            "status": "completed",
            "result": verdict,
        }
        run_status, created = profile.request("POST", "/runs", token=user.token, json=row)
        if run_status >= 400:
            return relay((run_status, created))
        metrics.inc("gateway_runs_recorded")
        return JSONResponse({"idea": saved, "run": created}, status_code=201)

    @app.post("/api/runs/{run_id}/whatif")
    def whatif(user: Auth, run_id: str, body: WhatIfIn) -> dict[str, Any]:
        return act("whatif", user, run_id, body)

    return app


def _valid_id(value: str) -> bool:
    import re

    return bool(re.fullmatch(ID, value))


def _require_id(value: str) -> None:
    if not _valid_id(value):
        raise HTTPException(status_code=422, detail="invalid id")


def app_factory() -> FastAPI:
    return create_app(Settings.from_env())
