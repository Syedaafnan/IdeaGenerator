"""Settings read from environment variables. No secrets live in files."""

from __future__ import annotations

import os
from dataclasses import dataclass

MIN_SECRET_LENGTH = 32


@dataclass(frozen=True)
class Settings:
    database_url: str
    jwt_secret: str
    jwt_ttl_minutes: int = 60
    redis_url: str | None = None
    cache_ttl_seconds: int = 86400

    def __post_init__(self) -> None:
        if len(self.jwt_secret) < MIN_SECRET_LENGTH:
            raise ValueError(f"JWT_SECRET must be at least {MIN_SECRET_LENGTH} characters")
        if not self.database_url:
            raise ValueError("DATABASE_URL must be set")

    @classmethod
    def from_env(cls) -> Settings:
        missing = [n for n in ("DATABASE_URL", "JWT_SECRET") if not os.environ.get(n)]
        if missing:
            raise RuntimeError("missing required environment variables: " + ", ".join(missing))
        return cls(
            database_url=os.environ["DATABASE_URL"],
            jwt_secret=os.environ["JWT_SECRET"],
            jwt_ttl_minutes=int(os.environ.get("JWT_TTL_MINUTES", "60")),
            redis_url=os.environ.get("REDIS_URL") or None,
            cache_ttl_seconds=int(os.environ.get("CACHE_TTL_SECONDS", "86400")),
        )
