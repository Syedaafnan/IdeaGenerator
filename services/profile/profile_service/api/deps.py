from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from profile_service.cache import VerdictCache
from profile_service.errors import InvalidTokenError
from profile_service.repositories import UserRepository
from profile_service.security import PasswordService, TokenService
from profile_service.services import AuthService, IdeaService, ProfileService, RunService

_bearer = HTTPBearer(auto_error=False)


def get_session(request: Request) -> Iterator[Session]:
    session = request.app.state.session_factory()
    try:
        yield session
    finally:
        session.close()


SessionDep = Annotated[Session, Depends(get_session)]


def get_current_user_id(
    request: Request,
    session: SessionDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> str:
    if credentials is None:
        raise InvalidTokenError()
    tokens: TokenService = request.app.state.tokens
    user_id = tokens.verify(credentials.credentials)
    if UserRepository(session).get(user_id) is None:
        raise InvalidTokenError()
    return user_id


CurrentUser = Annotated[str, Depends(get_current_user_id)]


def get_auth_service(request: Request, session: SessionDep) -> AuthService:
    passwords: PasswordService = request.app.state.passwords
    tokens: TokenService = request.app.state.tokens
    return AuthService(session, passwords, tokens)


def get_profile_service(session: SessionDep) -> ProfileService:
    return ProfileService(session)


def get_idea_service(session: SessionDep) -> IdeaService:
    return IdeaService(session)


def get_run_service(session: SessionDep) -> RunService:
    return RunService(session)


def get_cache(request: Request) -> VerdictCache:
    cache: VerdictCache = request.app.state.cache
    return cache


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
ProfileServiceDep = Annotated[ProfileService, Depends(get_profile_service)]
IdeaServiceDep = Annotated[IdeaService, Depends(get_idea_service)]
RunServiceDep = Annotated[RunService, Depends(get_run_service)]
CacheDep = Annotated[VerdictCache, Depends(get_cache)]
