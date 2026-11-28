from __future__ import annotations

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from profile_service.models import ProfileVersion
from profile_service.repositories import (
    IdeaRepository,
    ProfileRepository,
    RunRepository,
    UserRepository,
)


def make_user(session: Session, email: str = "u@example.com") -> str:
    user = UserRepository(session).add(email, "hash")
    session.commit()
    return user.id


def test_user_add_and_lookup(session: Session) -> None:
    repo = UserRepository(session)
    uid = make_user(session)
    assert repo.get(uid) is not None
    found = repo.get_by_email("u@example.com")
    assert found is not None and found.id == uid
    assert repo.get_by_email("other@example.com") is None


def test_user_email_is_unique(session: Session) -> None:
    make_user(session)
    with pytest.raises(IntegrityError):
        UserRepository(session).add("u@example.com", "hash2")


def test_profile_versions_increment(session: Session) -> None:
    uid = make_user(session)
    repo = ProfileRepository(session)
    assert repo.latest(uid) is None
    assert repo.add_next_version(uid, {"goal": "course"}).version == 1
    assert repo.add_next_version(uid, {"goal": "startup"}).version == 2
    session.commit()
    latest = repo.latest(uid)
    assert latest is not None and latest.version == 2
    old = repo.get(uid, 1)
    assert old is not None and old.data == {"goal": "course"}


def test_profile_version_unique_per_user(session: Session) -> None:
    uid = make_user(session)
    session.add_all(
        [
            ProfileVersion(user_id=uid, version=1, data={}),
            ProfileVersion(user_id=uid, version=1, data={}),
        ]
    )
    with pytest.raises(IntegrityError):
        session.flush()


def test_idea_versions_and_latest_listing(session: Session) -> None:
    uid, other = make_user(session), make_user(session, "o@example.com")
    repo = IdeaRepository(session)
    repo.create("i1", uid)
    repo.add_next_version("i1", {"title": "v1"}, [])
    repo.add_next_version("i1", {"title": "v2"}, [])
    repo.create("i2", other)
    repo.add_next_version("i2", {"title": "x"}, [])
    session.commit()
    assert [v.version for v in repo.versions("i1")] == [1, 2]
    latest = repo.latest_version("i1")
    assert latest is not None and latest.data["title"] == "v2"
    mine = repo.latest_versions_for_user(uid)
    assert [(v.idea_id, v.version) for v in mine] == [("i1", 2)]


def test_run_add_update_and_list(session: Session) -> None:
    uid = make_user(session)
    repo = RunRepository(session)
    row = repo.add(
        user_id=uid,
        mode="discover",
        idea_id=None,
        idea_version=None,
        profile_version=1,
        rubric_version="r1",
        status="pending",
        verdict=None,
        result=None,
    )
    repo.update(row, status="completed", verdict="GO", result={"verdict": "GO"})
    session.commit()
    fetched = repo.get(row.id)
    assert fetched is not None and fetched.status == "completed" and fetched.verdict == "GO"
    assert [r.id for r in repo.list_for_user(uid)] == [row.id]
    assert repo.list_for_user("nobody") == []


def test_datetimes_come_back_timezone_aware(session: Session) -> None:
    uid = make_user(session)
    session.expire_all()
    user = UserRepository(session).get(uid)
    assert user is not None and user.created_at.tzinfo is not None
