from __future__ import annotations

import os
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from profile_service import models  # noqa: F401
from profile_service.config import Settings
from profile_service.db import Base

ROOT = Path(__file__).resolve().parent.parent


def alembic_config(url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def test_upgrade_matches_models_and_downgrades(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'm.db'}"
    command.upgrade(alembic_config(url), "head")
    engine = create_engine(url)
    tables = set(inspect(engine).get_table_names())
    assert {"users", "profile_versions", "ideas", "idea_versions", "runs"} <= tables
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == []
    command.downgrade(alembic_config(url), "base")
    assert "users" not in set(inspect(engine).get_table_names())


def test_settings_require_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("JWT_SECRET", raising=False)
    with pytest.raises(RuntimeError):
        Settings.from_env()
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    monkeypatch.setenv("JWT_SECRET", "short")
    with pytest.raises(ValueError):
        Settings.from_env()
    monkeypatch.setenv("JWT_SECRET", "x" * 40)
    monkeypatch.setenv("REDIS_URL", "")
    cfg = Settings.from_env()
    assert cfg.redis_url is None and cfg.cache_ttl_seconds == 86400


@pytest.mark.skipif(
    not os.environ.get("PROFILE_TEST_DATABASE_URL"),
    reason="needs PROFILE_TEST_DATABASE_URL (real Postgres)",
)
def test_postgres_upgrade_matches_models_and_downgrades() -> None:
    url = os.environ["PROFILE_TEST_DATABASE_URL"]
    command.upgrade(alembic_config(url), "head")
    engine = create_engine(url)
    assert {"users", "profile_versions", "ideas", "idea_versions", "runs"} <= set(
        inspect(engine).get_table_names()
    )
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), Base.metadata) == []
    command.downgrade(alembic_config(url), "base")
    assert "users" not in set(inspect(engine).get_table_names())
    engine.dispose()
