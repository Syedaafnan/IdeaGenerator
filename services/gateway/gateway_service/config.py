"""Gateway settings. Every address and limit is read from the environment at start, so the same
image runs everywhere and no address is baked in."""

from __future__ import annotations

import os

from pydantic import BaseModel, Field


class Settings(BaseModel):
    profile_url: str
    ideation_url: str | None = None
    orchestrator_url: str | None = None
    rate_limit_per_minute: int = Field(default=120, ge=1)
    auth_rate_limit_per_minute: int = Field(default=10, ge=1)
    max_body_bytes: int = Field(default=100_000, ge=1)
    cors_origins: list[str] = Field(default_factory=list)
    token_cache_seconds: float = Field(default=30.0, ge=0)
    upstream_timeout: float = Field(default=20.0, gt=0)
    discover_timeout: float = Field(default=240.0, gt=0)
    # Signs run ids so any replica can check who owns a run. Shared by all replicas.
    run_id_secret: str | None = None
    approval_extra_usd: float = Field(default=1.0, gt=0)
    poll_seconds: float = Field(default=0.7, gt=0)

    @classmethod
    def from_env(cls) -> Settings:
        env = os.environ
        profile_url = env.get("PROFILE_URL")
        if not profile_url:
            raise RuntimeError("PROFILE_URL is required")
        values: dict[str, object] = {"profile_url": profile_url}
        for field, name in (
            ("ideation_url", "IDEATION_URL"),
            ("orchestrator_url", "ORCHESTRATOR_URL"),
            ("rate_limit_per_minute", "RATE_LIMIT_PER_MINUTE"),
            ("auth_rate_limit_per_minute", "AUTH_RATE_LIMIT_PER_MINUTE"),
            ("max_body_bytes", "MAX_BODY_BYTES"),
            ("token_cache_seconds", "TOKEN_CACHE_SECONDS"),
            ("upstream_timeout", "UPSTREAM_TIMEOUT"),
            ("discover_timeout", "DISCOVER_TIMEOUT"),
            ("run_id_secret", "RUN_ID_SECRET"),
            ("approval_extra_usd", "APPROVAL_EXTRA_USD"),
            ("poll_seconds", "POLL_SECONDS"),
        ):
            if env.get(name):
                values[field] = env[name]
        if env.get("CORS_ORIGINS"):
            values["cors_origins"] = [
                o.strip() for o in env["CORS_ORIGINS"].split(",") if o.strip()
            ]
        return cls.model_validate(values)

    @property
    def mode(self) -> str:
        return "orchestrator" if self.orchestrator_url else "direct"
