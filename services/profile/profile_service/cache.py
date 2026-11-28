"""Verdict cache. Keys carry the profile version and the rubric version.

A change of either version gives a different key, so an old verdict can never be served
for a new profile or a new rubric. Redis is used when REDIS_URL is set, otherwise an
in-memory backend with the same interface.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable
from typing import Protocol

import redis
from idea_schemas.models import VerdictResult
from pydantic import ValidationError

log = logging.getLogger(__name__)

_PART = re.compile(r"^[A-Za-z0-9._-]+$")
STAT_NAMES = ("hits", "misses", "sets")


class BackendError(Exception):
    """The cache backend could not be reached."""


def verdict_key(idea_id: str, profile_version: int, rubric_version: str) -> str:
    """verdict:{idea_id}:{profile_version}:{rubric_version}"""
    if not _PART.match(idea_id) or not _PART.match(rubric_version):
        raise ValueError("idea_id and rubric_version may only use letters, digits, . _ -")
    if profile_version < 1:
        raise ValueError("profile_version must be 1 or more")
    return f"verdict:{idea_id}:{profile_version}:{rubric_version}"


class CacheBackend(Protocol):
    name: str

    def get(self, key: str) -> str | None: ...

    def set(self, key: str, value: str, ttl_seconds: int) -> None: ...

    def incr(self, counter: str) -> None: ...

    def counter(self, counter: str) -> int: ...

    def ping(self) -> bool: ...


class MemoryBackend:
    name = "memory"

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._data: dict[str, tuple[str, float]] = {}
        self._counters: dict[str, int] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> str | None:
        with self._lock:
            item = self._data.get(key)
            if item is None:
                return None
            value, expires = item
            if expires <= self._clock():
                del self._data[key]
                return None
            return value

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        with self._lock:
            self._data[key] = (value, self._clock() + ttl_seconds)

    def incr(self, counter: str) -> None:
        with self._lock:
            self._counters[counter] = self._counters.get(counter, 0) + 1

    def counter(self, counter: str) -> int:
        with self._lock:
            return self._counters.get(counter, 0)

    def ping(self) -> bool:
        return True


class RedisBackend:
    name = "redis"
    _STATS_PREFIX = "cache:stats:"

    def __init__(self, client: redis.Redis) -> None:
        self._client = client

    def get(self, key: str) -> str | None:
        try:
            value = self._client.get(key)
        except redis.RedisError as exc:
            raise BackendError(str(exc)) from exc
        if value is None:
            return None
        return value.decode() if isinstance(value, bytes) else str(value)

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        try:
            self._client.set(key, value, ex=ttl_seconds)
        except redis.RedisError as exc:
            raise BackendError(str(exc)) from exc

    def incr(self, counter: str) -> None:
        try:
            self._client.incr(self._STATS_PREFIX + counter)
        except redis.RedisError as exc:
            raise BackendError(str(exc)) from exc

    def counter(self, counter: str) -> int:
        try:
            value = self._client.get(self._STATS_PREFIX + counter)
        except redis.RedisError as exc:
            raise BackendError(str(exc)) from exc
        return int(value) if value else 0

    def ping(self) -> bool:
        try:
            return bool(self._client.ping())
        except redis.RedisError:
            return False


def build_backend(redis_url: str | None) -> CacheBackend:
    if redis_url:
        return RedisBackend(redis.Redis.from_url(redis_url, socket_timeout=2.0))
    return MemoryBackend()


class VerdictCache:
    """Typed verdict cache with hit and miss counters."""

    def __init__(self, backend: CacheBackend, default_ttl_seconds: int = 86400) -> None:
        self.backend = backend
        self.default_ttl_seconds = default_ttl_seconds

    def get(self, idea_id: str, profile_version: int, rubric_version: str) -> VerdictResult | None:
        key = verdict_key(idea_id, profile_version, rubric_version)
        result: VerdictResult | None = None
        try:
            raw = self.backend.get(key)
            if raw is not None:
                result = VerdictResult.model_validate_json(raw)
        except BackendError:
            log.warning("cache backend error on get, treating as miss")
        except ValidationError:
            log.warning("unreadable cache entry for %s, treating as miss", key)
        self._count("hits" if result is not None else "misses")
        return result

    def put(
        self,
        idea_id: str,
        profile_version: int,
        rubric_version: str,
        verdict: VerdictResult,
        ttl_seconds: int | None = None,
    ) -> str:
        key = verdict_key(idea_id, profile_version, rubric_version)
        self.backend.set(key, verdict.model_dump_json(), ttl_seconds or self.default_ttl_seconds)
        self._count("sets")
        return key

    def stats(self) -> dict[str, int | float | str]:
        hits = self.backend.counter("hits")
        misses = self.backend.counter("misses")
        total = hits + misses
        return {
            "backend": self.backend.name,
            "hits": hits,
            "misses": misses,
            "sets": self.backend.counter("sets"),
            "hit_ratio": round(hits / total, 4) if total else 0.0,
        }

    def _count(self, name: str) -> None:
        try:
            self.backend.incr(name)
        except BackendError:
            log.warning("could not update cache counter %s", name)
