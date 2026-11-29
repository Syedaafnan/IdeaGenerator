"""Shared test helpers. No test makes a real network call: everything uses MockTransport."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from app.cache import MemoryCache
from app.config import RateLimit, Settings
from app.fetcher import Fetcher

FIXTURES = Path(__file__).parent / "fixtures"
Handler = Callable[[httpx.Request], httpx.Response]


def fixture_text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def json_response(name: str) -> httpx.Response:
    return httpx.Response(
        200, text=fixture_text(name), headers={"content-type": "application/json"}
    )


class FakeTime:
    """Fake clock and sleep so tests are instant and exact."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make_settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "default_rate_limit": RateLimit(rate_per_second=1000, burst=1000),
        "backoff_base_seconds": 0.5,
        "max_retries": 2,
    }
    base.update(overrides)
    return Settings.model_validate(base)


def make_fetcher(
    handler: Handler, settings: Settings | None = None, fake: FakeTime | None = None
) -> tuple[Fetcher, list[httpx.Request], FakeTime]:
    """Build a fetcher whose HTTP goes to `handler`. Returns the fetcher and the request log."""
    seen: list[httpx.Request] = []
    fake = fake or FakeTime()

    def logging_handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(logging_handler))
    fetcher = Fetcher(
        settings or make_settings(),
        client,
        MemoryCache(clock=fake.clock),
        sleep=fake.sleep,
        clock=fake.clock,
    )
    return fetcher, seen, fake


@pytest.fixture
def fake_time() -> FakeTime:
    return FakeTime()
