from __future__ import annotations

import os
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from profile_service.cache import MemoryBackend
from profile_service.config import Settings
from profile_service.db import Base, make_engine, make_session_factory
from profile_service.main import create_app

# Set PROFILE_TEST_DATABASE_URL (for example
# postgresql+psycopg2://postgres:test@127.0.0.1:55432/profile_test) to run the whole suite
# against real Postgres instead of in-memory SQLite. Every test then starts on an empty schema.
PG_URL = os.environ.get("PROFILE_TEST_DATABASE_URL")
DB_URL = PG_URL or "sqlite+pysqlite:///:memory:"

SECRET = "test-secret-that-is-long-enough-for-hs256"
PROFILE = {
    "goal": "startup",
    "weekly_hours": 10,
    "weeks_available": 8,
    "skills": ["python"],
    "interests": ["education"],
    "compute": "laptop",
}


def reset_schema(url: str) -> None:
    """Empty the public schema of the test Postgres database."""
    eng = make_engine(url)
    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    eng.dispose()


@pytest.fixture(autouse=True)
def clean_database() -> None:
    if PG_URL:
        reset_schema(PG_URL)


@pytest.fixture
def settings() -> Settings:
    return Settings(database_url=DB_URL, jwt_secret=SECRET)


@pytest.fixture
def engine() -> Iterator[Engine]:
    eng = make_engine(DB_URL)
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    with make_session_factory(engine)() as s:
        yield s


@pytest.fixture
def backend() -> MemoryBackend:
    return MemoryBackend()


@pytest.fixture
def client(settings: Settings, backend: MemoryBackend) -> Iterator[TestClient]:
    app = create_app(settings, cache_backend=backend, create_tables=True)
    with TestClient(app) as c:
        yield c


def signup(client: TestClient, email: str = "a@example.com") -> dict[str, str]:
    r = client.post("/auth/signup", json={"email": email, "password": "correct horse"})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def auth(client: TestClient) -> dict[str, str]:
    return signup(client)


def score(dimension: str, value: float | None, evidence: bool = True) -> dict[str, Any]:
    if value is None:
        return {"dimension": dimension, "abstained": True, "rubric_version": "r1"}
    return {
        "dimension": dimension,
        "score": value,
        "confidence": 0.8,
        "evidence_ids": ["e1"] if evidence else [],
        "rubric_version": "r1",
    }


def verdict_json(profile_version: int = 1, rubric_version: str = "r1") -> dict[str, Any]:
    return {
        "verdict": "GO",
        "score": 78.5,
        "confidence": 0.7,
        "profile_version": profile_version,
        "rubric_version": rubric_version,
        "config_version": "c1",
    }
