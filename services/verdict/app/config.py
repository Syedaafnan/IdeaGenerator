"""Load the verdict rules. Path comes from VERDICT_CONFIG_PATH (YAML or JSON)."""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

import yaml
from idea_schemas import VerdictConfig

ENV_VAR = "VERDICT_CONFIG_PATH"
DEFAULT_VERSION = "v1"


class ConfigError(RuntimeError):
    pass


def load_config(path: str | None = None) -> VerdictConfig:
    """Read the config file at path, or at VERDICT_CONFIG_PATH, or return the built-in default."""
    chosen = path or os.environ.get(ENV_VAR)
    if not chosen:
        return VerdictConfig(version=DEFAULT_VERSION)
    p = Path(chosen)
    try:
        text = p.read_text(encoding="utf-8")
        data = json.loads(text) if p.suffix.lower() == ".json" else yaml.safe_load(text)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise ConfigError(f"cannot read config {chosen}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"config {chosen} must be a mapping")
    try:
        return VerdictConfig.model_validate(data)
    except ValueError as exc:
        raise ConfigError(f"invalid config {chosen}: {exc}") from exc


@lru_cache(maxsize=1)
def get_config() -> VerdictConfig:
    return load_config()
