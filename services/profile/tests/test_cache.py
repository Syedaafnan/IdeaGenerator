from __future__ import annotations

import fakeredis
import pytest
from fastapi.testclient import TestClient
from httpx import Response
from idea_schemas.models import VerdictResult

from profile_service.cache import (
    BackendError,
    MemoryBackend,
    RedisBackend,
    VerdictCache,
    build_backend,
    verdict_key,
)
from profile_service.config import Settings
from profile_service.main import create_app
from tests.conftest import verdict_json


def put(client: TestClient, idea: str = "i1", pv: int = 1, rv: str = "r1") -> int:
    body = {
        "idea_id": idea,
        "profile_version": pv,
        "rubric_version": rv,
        "verdict": verdict_json(pv, rv),
    }
    status: int = client.put("/cache/verdict", json=body).status_code
    return status


def get(client: TestClient, idea: str = "i1", pv: int = 1, rv: str = "r1") -> Response:
    response: Response = client.get(
        "/cache/verdict", params={"idea_id": idea, "profile_version": pv, "rubric_version": rv}
    )
    return response


def test_key_contains_both_versions() -> None:
    assert verdict_key("idea7", 3, "rubric-2") == "verdict:idea7:3:rubric-2"
    assert verdict_key("idea7", 4, "rubric-2") != verdict_key("idea7", 3, "rubric-2")
    assert verdict_key("idea7", 3, "rubric-3") != verdict_key("idea7", 3, "rubric-2")
    with pytest.raises(ValueError):
        verdict_key("a:b", 1, "r1")
    with pytest.raises(ValueError):
        verdict_key("a", 0, "r1")


def test_miss_then_hit_with_header(client: TestClient) -> None:
    first = get(client)
    assert first.status_code == 404 and first.headers["X-Cache"] == "MISS"
    assert put(client) == 200
    second = get(client)
    assert second.status_code == 200 and second.headers["X-Cache"] == "HIT"
    assert second.json()["verdict"] == "GO"


def test_new_profile_version_or_rubric_version_misses(client: TestClient) -> None:
    put(client, pv=1, rv="r1")
    assert get(client, pv=1, rv="r1").headers["X-Cache"] == "HIT"
    assert get(client, pv=2, rv="r1").headers["X-Cache"] == "MISS"
    assert get(client, pv=1, rv="r2").headers["X-Cache"] == "MISS"
    assert get(client, idea="other", pv=1, rv="r1").headers["X-Cache"] == "MISS"


def test_stats_make_hits_and_misses_visible(client: TestClient) -> None:
    get(client)  # miss
    put(client)
    get(client)  # hit
    get(client)  # hit
    stats = client.get("/cache/stats").json()
    assert stats == {"backend": "memory", "hits": 2, "misses": 1, "sets": 1, "hit_ratio": 0.6667}


def test_put_rejects_version_mismatch_and_bad_ids(client: TestClient) -> None:
    body = {
        "idea_id": "i1",
        "profile_version": 2,
        "rubric_version": "r1",
        "verdict": verdict_json(1, "r1"),
    }
    assert client.put("/cache/verdict", json=body).status_code == 422
    bad = {**body, "idea_id": "a:b", "profile_version": 1}
    assert client.put("/cache/verdict", json=bad).status_code == 422
    assert get(client, idea="a:b").status_code == 422


def test_memory_backend_expires_entries() -> None:
    now = [0.0]
    cache = VerdictCache(MemoryBackend(clock=lambda: now[0]))
    result = VerdictResult.model_validate(verdict_json())
    cache.put("i1", 1, "r1", result, ttl_seconds=10)
    assert cache.get("i1", 1, "r1") is not None
    now[0] = 11.0
    assert cache.get("i1", 1, "r1") is None
    assert cache.stats()["hits"] == 1 and cache.stats()["misses"] == 1


def test_redis_backend_with_fakeredis() -> None:
    cache = VerdictCache(RedisBackend(fakeredis.FakeRedis()))
    result = VerdictResult.model_validate(verdict_json(2, "r9"))
    assert cache.get("i1", 2, "r9") is None
    key = cache.put("i1", 2, "r9", result)
    assert key == "verdict:i1:2:r9"
    assert cache.get("i1", 2, "r9") == result
    assert cache.get("i1", 3, "r9") is None
    stats = cache.stats()
    assert (stats["backend"], stats["hits"], stats["misses"], stats["sets"]) == ("redis", 1, 2, 1)


def test_redis_counters_are_shared_between_instances() -> None:
    server = fakeredis.FakeServer()
    a = VerdictCache(RedisBackend(fakeredis.FakeRedis(server=server)))
    b = VerdictCache(RedisBackend(fakeredis.FakeRedis(server=server)))
    a.get("i1", 1, "r1")
    b.get("i1", 1, "r1")
    assert a.stats()["misses"] == 2


def test_corrupt_entry_counts_as_miss() -> None:
    backend = MemoryBackend()
    backend.set(verdict_key("i1", 1, "r1"), "not json", 60)
    cache = VerdictCache(backend)
    assert cache.get("i1", 1, "r1") is None
    assert cache.stats()["misses"] == 1


class DownBackend(MemoryBackend):
    def get(self, key: str) -> str | None:
        raise BackendError("down")

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        raise BackendError("down")


def test_backend_outage_is_a_miss_on_read_and_503_on_write(settings: Settings) -> None:
    app = create_app(settings, cache_backend=DownBackend(), create_tables=True)
    with TestClient(app) as c:
        assert get(c).headers["X-Cache"] == "MISS"
        assert put(c) == 503


def test_no_redis_url_falls_back_to_memory() -> None:
    assert build_backend(None).name == "memory"
    assert build_backend("redis://localhost:6379/0").name == "redis"
