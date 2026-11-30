"""Settings for the Tool Layer, loaded from a YAML file plus environment variables."""

from __future__ import annotations

import os
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

DEFAULT_ALLOW_LIST = [
    "hacker-news.firebaseio.com",
    "hn.algolia.com",
    "api.github.com",
    "github.com",
    "api.producthunt.com",
    "www.reddit.com",
    "oauth.reddit.com",
    "api.stackexchange.com",
]
DEFAULT_ROBOTS_EXEMPT = [
    "hacker-news.firebaseio.com",
    "hn.algolia.com",
    "api.github.com",
    "api.producthunt.com",
    "oauth.reddit.com",
    "api.stackexchange.com",
]
DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "tools-config.yaml"


class RateLimit(BaseModel):
    rate_per_second: float = Field(default=2.0, gt=0)
    burst: int = Field(default=5, ge=1)


class Settings(BaseModel):
    user_agent: str = "IdeaGeneratorBot/1.0 (university course project, read only research)"
    robots_agent: str = "IdeaGeneratorBot"
    allow_list: list[str] = Field(default_factory=lambda: list(DEFAULT_ALLOW_LIST))
    robots_exempt: list[str] = Field(default_factory=lambda: list(DEFAULT_ROBOTS_EXEMPT))
    default_rate_limit: RateLimit = Field(default_factory=RateLimit)
    domain_rate_limits: dict[str, RateLimit] = Field(default_factory=dict)
    max_wait_seconds: float = Field(default=2.0, ge=0)
    cache_ttl_seconds: int = Field(default=300, ge=0)
    robots_ttl_seconds: int = Field(default=3600, ge=0)
    timeout_seconds: float = Field(default=10.0, gt=0)
    max_retries: int = Field(default=2, ge=0, le=6)
    backoff_base_seconds: float = Field(default=0.5, ge=0)
    backoff_max_seconds: float = Field(default=8.0, ge=0)
    max_response_bytes: int = Field(default=1_000_000, ge=1)
    max_redirects: int = Field(default=3, ge=0, le=10)
    redis_url: str | None = None

    def rate_limit_for(self, host: str) -> RateLimit:
        return self.domain_rate_limits.get(host, self.default_rate_limit)


def load_settings(path: str | os.PathLike[str] | None = None) -> Settings:
    """Load settings from TOOLS_CONFIG_PATH (or the bundled default) and REDIS_URL."""
    env_path = os.environ.get("TOOLS_CONFIG_PATH")
    chosen = Path(path) if path else Path(env_path or DEFAULT_CONFIG_PATH)
    data: dict[str, object] = {}
    if chosen.is_file():
        loaded = yaml.safe_load(chosen.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            data = {str(k): v for k, v in loaded.items()}
    settings = Settings.model_validate(data)
    redis_url = os.environ.get("REDIS_URL")
    if redis_url:
        settings = settings.model_copy(update={"redis_url": redis_url})
    return settings
