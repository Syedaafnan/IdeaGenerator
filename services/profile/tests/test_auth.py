from __future__ import annotations

from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from profile_service.errors import InvalidTokenError
from profile_service.models import User
from profile_service.security import PasswordService, TokenService
from tests.conftest import SECRET, signup


def test_signup_returns_token_and_never_stores_plain_password(client: TestClient) -> None:
    r = client.post("/auth/signup", json={"email": "A@Example.com", "password": "correct horse"})
    assert r.status_code == 201
    body = r.json()
    assert body["token_type"] == "bearer" and body["user"]["email"] == "a@example.com"
    with client.app.state.session_factory() as s:  # type: ignore[attr-defined]
        user = s.scalar(select(User))
        assert user is not None
        assert "correct horse" not in user.password_hash
        assert user.password_hash.startswith("$argon2")


def test_duplicate_signup_is_rejected_case_insensitively(client: TestClient) -> None:
    signup(client, "dup@example.com")
    r = client.post("/auth/signup", json={"email": "DUP@example.com", "password": "correct horse"})
    assert r.status_code == 409


def test_signup_validation(client: TestClient) -> None:
    assert (
        client.post("/auth/signup", json={"email": "bad", "password": "correct horse"}).status_code
        == 422
    )
    assert (
        client.post("/auth/signup", json={"email": "a@b.co", "password": "short"}).status_code
        == 422
    )


def test_login_ok_and_wrong_password(client: TestClient) -> None:
    signup(client, "l@example.com")
    ok = client.post("/auth/login", json={"email": "l@example.com", "password": "correct horse"})
    assert ok.status_code == 200 and ok.json()["access_token"]
    bad = client.post("/auth/login", json={"email": "l@example.com", "password": "wrong password"})
    assert bad.status_code == 401
    unknown = client.post(
        "/auth/login", json={"email": "no@example.com", "password": "correct horse"}
    )
    assert unknown.status_code == 401
    assert bad.json() == unknown.json()  # no hint whether the email exists


def test_protected_routes_need_a_valid_token(client: TestClient) -> None:
    assert client.get("/profile").status_code == 401
    assert client.get("/profile", headers={"Authorization": "Bearer junk"}).status_code == 401
    expired = TokenService(SECRET, ttl_minutes=1).issue(
        "u", now=datetime.now(UTC) - timedelta(hours=1)
    )
    assert client.get("/profile", headers={"Authorization": f"Bearer {expired}"}).status_code == 401
    unknown_user = TokenService(SECRET).issue("ghost")
    r = client.get("/profile", headers={"Authorization": f"Bearer {unknown_user}"})
    assert r.status_code == 401


def test_password_hashes_are_salted() -> None:
    svc = PasswordService()
    h1, h2 = svc.hash("same password"), svc.hash("same password")
    assert h1 != h2
    assert svc.verify("same password", h1) and not svc.verify("other", h1)
    assert not svc.verify("same password", "not-a-hash")


def test_token_signed_with_other_secret_is_rejected() -> None:
    forged = jwt.encode(
        {"sub": "u", "exp": datetime.now(UTC) + timedelta(hours=1)},
        "a-different-secret-that-is-long-enough",
        algorithm="HS256",
    )
    with pytest.raises(InvalidTokenError):
        TokenService(SECRET).verify(forged)
    no_exp = jwt.encode({"sub": "u"}, SECRET, algorithm="HS256")
    with pytest.raises(InvalidTokenError):
        TokenService(SECRET).verify(no_exp)
    assert TokenService(SECRET).verify(TokenService(SECRET).issue("abc")) == "abc"
