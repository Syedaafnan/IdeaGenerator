from __future__ import annotations

import pytest
from idea_schemas.models import VerdictResult
from sqlalchemy.orm import Session

from profile_service.errors import (
    ConflictError,
    DuplicateEmailError,
    InvalidCredentialsError,
    InvalidInputError,
    NotFoundError,
)
from profile_service.schemas import IdeaIn, RunIn, RunPatch
from profile_service.security import PasswordService, TokenService
from profile_service.services import AuthService, IdeaService, ProfileService, RunService
from tests.conftest import PROFILE, SECRET, score, verdict_json


@pytest.fixture
def auth_service(session: Session) -> AuthService:
    return AuthService(session, PasswordService(), TokenService(SECRET))


@pytest.fixture
def user_id(auth_service: AuthService) -> str:
    return auth_service.signup("svc@example.com", "correct horse").user.user_id


def test_signup_then_login(auth_service: AuthService) -> None:
    created = auth_service.signup("x@example.com", "correct horse")
    again = auth_service.login("x@example.com", "correct horse")
    assert again.user.user_id == created.user.user_id


def test_signup_duplicate_and_bad_login(auth_service: AuthService) -> None:
    auth_service.signup("x@example.com", "correct horse")
    with pytest.raises(DuplicateEmailError):
        auth_service.signup("x@example.com", "another pass")
    with pytest.raises(InvalidCredentialsError):
        auth_service.login("x@example.com", "wrong")
    with pytest.raises(InvalidCredentialsError):
        auth_service.login("nobody@example.com", "wrong")


def test_profile_service_versions(session: Session, user_id: str) -> None:
    svc = ProfileService(session)
    with pytest.raises(NotFoundError):
        svc.get(user_id)
    first = svc.update(user_id, PROFILE)
    second = svc.update(user_id, {**PROFILE, "goal": "course"})
    assert (first.version, second.version) == (1, 2)
    assert svc.get(user_id).goal == "course"
    assert svc.get(user_id, 1).goal == "startup"
    with pytest.raises(NotFoundError):
        svc.get(user_id, 9)


def test_profile_service_ignores_client_ids_and_validates(session: Session, user_id: str) -> None:
    svc = ProfileService(session)
    saved = svc.update(user_id, {**PROFILE, "profile_id": "evil", "version": 99})
    assert saved.profile_id == user_id and saved.version == 1
    with pytest.raises(InvalidInputError):
        svc.update(user_id, {**PROFILE, "weekly_hours": -1})


def test_idea_service_versioning_and_ownership(session: Session, user_id: str) -> None:
    svc = IdeaService(session)
    body = IdeaIn(title="T", description="D", target_user="U", scores=[])
    first = svc.create_or_version(user_id, body)
    second = svc.create_or_version(user_id, body.model_copy(update={"idea_id": first.idea_id}))
    assert (first.version, second.version) == (1, 2)
    other = AuthService(session, PasswordService(), TokenService(SECRET)).signup(
        "o@example.com", "correct horse"
    )
    with pytest.raises(ConflictError):
        svc.create_or_version(
            other.user.user_id, body.model_copy(update={"idea_id": first.idea_id})
        )
    with pytest.raises(NotFoundError):
        svc.versions(other.user.user_id, first.idea_id)


def test_compare_covers_all_six_dimensions(session: Session, user_id: str) -> None:
    svc = IdeaService(session)
    a = svc.create_or_version(
        user_id,
        IdeaIn.model_validate(
            {
                "title": "A",
                "description": "d",
                "target_user": "u",
                "scores": [score("demand", 4.0), score("risk", None)],
            }
        ),
    )
    b = svc.create_or_version(
        user_id,
        IdeaIn.model_validate(
            {"title": "B", "description": "d", "target_user": "u", "scores": [score("demand", 3.0)]}
        ),
    )
    out = svc.compare(user_id, a.idea_id, b.idea_id)
    assert len(out.dimensions) == 6
    demand = next(r for r in out.dimensions if r.dimension == "demand")
    assert demand.delta == 1.0
    risk = next(r for r in out.dimensions if r.dimension == "risk")
    assert risk.a is not None and risk.a.abstained and risk.delta is None
    learning = next(r for r in out.dimensions if r.dimension == "learning")
    assert learning.a is None and learning.b is None


def test_run_service_needs_profile_and_tracks_versions(session: Session, user_id: str) -> None:
    runs = RunService(session)
    with pytest.raises(ConflictError):
        runs.create(user_id, RunIn(mode="discover", rubric_version="r1"))
    ProfileService(session).update(user_id, PROFILE)
    ProfileService(session).update(user_id, PROFILE)
    run = runs.create(user_id, RunIn(mode="discover", rubric_version="r1"))
    assert run.profile_version == 2 and run.status == "pending"
    done = runs.patch(
        user_id, run.run_id, RunPatch(result=VerdictResult.model_validate(verdict_json(2)))
    )
    assert done.verdict is not None and done.verdict.value == "GO"
    items = runs.history(user_id)
    assert len(items) == 1 and items[0].score == 78.5


def test_validate_run_needs_known_idea(session: Session, user_id: str) -> None:
    ProfileService(session).update(user_id, PROFILE)
    with pytest.raises(NotFoundError):
        RunService(session).create(
            user_id, RunIn(mode="validate", idea_id="nope", rubric_version="r1")
        )
