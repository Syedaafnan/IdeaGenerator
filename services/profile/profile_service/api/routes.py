from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Body, Query, Response, status
from fastapi.responses import JSONResponse
from idea_schemas.models import Profile, VerdictResult
from sqlalchemy import text

from profile_service.api.deps import (
    AuthServiceDep,
    CacheDep,
    CurrentUser,
    IdeaServiceDep,
    ProfileServiceDep,
    RunServiceDep,
    SessionDep,
)
from profile_service.cache import BackendError
from profile_service.errors import CacheUnavailableError, InvalidInputError
from profile_service.schemas import (
    ID_PATTERN,
    CacheStats,
    CacheVerdictPut,
    CompareOut,
    HistoryItem,
    IdeaIn,
    IdeaOut,
    LoginRequest,
    RunIn,
    RunOut,
    RunPatch,
    SignupRequest,
    TokenResponse,
)

router = APIRouter()
IdQuery = Annotated[str, Query(pattern=ID_PATTERN)]


@router.get("/health", tags=["ops"])
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready", tags=["ops"])
def ready(session: SessionDep) -> JSONResponse:
    try:
        session.execute(text("SELECT 1"))
    except Exception:
        return JSONResponse(
            status_code=503, content={"status": "not ready", "checks": {"database": "down"}}
        )
    return JSONResponse(content={"status": "ready", "checks": {"database": "ok"}})


@router.post("/auth/signup", status_code=status.HTTP_201_CREATED, tags=["auth"])
def signup(body: SignupRequest, auth: AuthServiceDep) -> TokenResponse:
    return auth.signup(body.email, body.password)


@router.post("/auth/login", tags=["auth"])
def login(body: LoginRequest, auth: AuthServiceDep) -> TokenResponse:
    return auth.login(body.email, body.password)


@router.get("/profile", tags=["profile"])
def get_profile(
    user_id: CurrentUser,
    profiles: ProfileServiceDep,
    version: Annotated[int | None, Query(ge=1)] = None,
) -> Profile:
    return profiles.get(user_id, version)


@router.put("/profile", tags=["profile"])
def put_profile(
    user_id: CurrentUser,
    profiles: ProfileServiceDep,
    body: Annotated[
        dict[str, Any],
        Body(
            description="Profile fields (goal, weekly_hours, weeks_available, skills, interests,"
            " compute). profile_id and version are assigned by the server."
        ),
    ],
) -> Profile:
    return profiles.update(user_id, body)


@router.get("/ideas", tags=["ideas"])
def list_ideas(user_id: CurrentUser, ideas: IdeaServiceDep) -> list[IdeaOut]:
    return ideas.list_latest(user_id)


@router.post("/ideas", status_code=status.HTTP_201_CREATED, tags=["ideas"])
def post_idea(user_id: CurrentUser, ideas: IdeaServiceDep, body: IdeaIn) -> IdeaOut:
    return ideas.create_or_version(user_id, body)


@router.get("/ideas/{idea_id}/versions", tags=["ideas"])
def idea_versions(user_id: CurrentUser, ideas: IdeaServiceDep, idea_id: str) -> list[IdeaOut]:
    return ideas.versions(user_id, idea_id)


@router.post("/runs", status_code=status.HTTP_201_CREATED, tags=["runs"])
def post_run(user_id: CurrentUser, runs: RunServiceDep, body: RunIn) -> RunOut:
    return runs.create(user_id, body)


@router.get("/runs/{run_id}", tags=["runs"])
def get_run(user_id: CurrentUser, runs: RunServiceDep, run_id: str) -> RunOut:
    return runs.get(user_id, run_id)


@router.patch("/runs/{run_id}", tags=["runs"])
def patch_run(user_id: CurrentUser, runs: RunServiceDep, run_id: str, body: RunPatch) -> RunOut:
    return runs.patch(user_id, run_id, body)


@router.get("/history", tags=["runs"])
def history(
    user_id: CurrentUser,
    runs: RunServiceDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[HistoryItem]:
    return runs.history(user_id, limit, offset)


@router.get("/compare", tags=["ideas"])
def compare(user_id: CurrentUser, ideas: IdeaServiceDep, a: IdQuery, b: IdQuery) -> CompareOut:
    return ideas.compare(user_id, a, b)


@router.get(
    "/cache/verdict",
    tags=["cache"],
    response_model=VerdictResult,
    responses={404: {"description": "cache miss (X-Cache: MISS)"}},
)
def get_cached_verdict(
    cache: CacheDep,
    idea_id: IdQuery,
    profile_version: Annotated[int, Query(ge=1)],
    rubric_version: IdQuery,
) -> Response:
    """HIT returns the stored verdict with X-Cache: HIT. A miss is a 404 with X-Cache: MISS."""
    result = cache.get(idea_id, profile_version, rubric_version)
    if result is None:
        return JSONResponse(
            status_code=404, content={"detail": "cache miss"}, headers={"X-Cache": "MISS"}
        )
    return Response(
        content=result.model_dump_json(), media_type="application/json", headers={"X-Cache": "HIT"}
    )


@router.put("/cache/verdict", tags=["cache"])
def put_cached_verdict(cache: CacheDep, body: CacheVerdictPut) -> dict[str, str]:
    if (
        body.verdict.profile_version != body.profile_version
        or body.verdict.rubric_version != body.rubric_version
    ):
        raise InvalidInputError("verdict versions must match profile_version and rubric_version")
    try:
        key = cache.put(
            body.idea_id,
            body.profile_version,
            body.rubric_version,
            body.verdict,
            body.ttl_seconds,
        )
    except BackendError as exc:
        raise CacheUnavailableError() from exc
    return {"key": key}


@router.get("/cache/stats", tags=["cache"])
def cache_stats(cache: CacheDep) -> CacheStats:
    return CacheStats.model_validate(cache.stats())
