"""Scout settings. Queries and limits live in config/scouts-config.yaml."""

from __future__ import annotations

import os
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "scouts-config.yaml"


class SourcePlan(BaseModel):
    name: str
    queries: list[str] = Field(default_factory=list)
    per_query_limit: int = Field(default=25, ge=1, le=50)
    pause_seconds: float = Field(default=1.0, ge=0)


class ScoutConfig(BaseModel):
    tools_url: str = "http://tools:8000"
    max_retries: int = Field(default=3, ge=0)
    backoff_seconds: float = Field(default=2.0, ge=0)
    max_text_chars: int = Field(default=2000, ge=10)
    min_text_chars: int = Field(default=20, ge=0)
    sources: list[SourcePlan] = Field(default_factory=list)


def load_config(path: str | Path | None = None) -> ScoutConfig:
    chosen = Path(path or os.environ.get("SCOUTS_CONFIG_PATH") or DEFAULT_CONFIG_PATH)
    data = yaml.safe_load(chosen.read_text(encoding="utf-8")) or {}
    cfg = ScoutConfig.model_validate(data)
    override = os.environ.get("TOOLS_URL")
    if override:
        cfg.tools_url = override
    return cfg
