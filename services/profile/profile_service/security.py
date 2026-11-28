"""Salted password hashing (argon2id) and signed tokens (JWT, HS256)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from profile_service.errors import InvalidTokenError


class PasswordService:
    """argon2 adds a random salt to every hash, so equal passwords hash differently."""

    def __init__(self) -> None:
        self._hasher = PasswordHasher()
        # Used to spend the same time when the email is unknown.
        self._dummy = self._hasher.hash("dummy-password-for-timing")

    def hash(self, password: str) -> str:
        return self._hasher.hash(password)

    def verify(self, password: str, password_hash: str) -> bool:
        try:
            return self._hasher.verify(password_hash, password)
        except (VerificationError, InvalidHashError):
            return False

    def verify_dummy(self, password: str) -> None:
        self.verify(password, self._dummy)


class TokenService:
    def __init__(self, secret: str, ttl_minutes: int = 60) -> None:
        self._secret = secret
        self._ttl = timedelta(minutes=ttl_minutes)

    def issue(self, user_id: str, now: datetime | None = None) -> str:
        issued = now or datetime.now(UTC)
        claims = {"sub": user_id, "iat": issued, "exp": issued + self._ttl}
        return jwt.encode(claims, self._secret, algorithm="HS256")

    def verify(self, token: str) -> str:
        try:
            claims = jwt.decode(
                token, self._secret, algorithms=["HS256"], options={"require": ["exp", "sub"]}
            )
        except jwt.PyJWTError as exc:
            raise InvalidTokenError() from exc
        sub = claims.get("sub")
        if not isinstance(sub, str) or not sub:
            raise InvalidTokenError()
        return sub
