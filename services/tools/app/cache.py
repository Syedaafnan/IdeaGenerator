"""Response cache. Redis when REDIS_URL works, otherwise memory, same interface."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any, Protocol

logger = logging.getLogger("tools.cache")


class Cache(Protocol):
    name: str

    async def get(self, key: str) -> str | None: ...

    async def set(self, key: str, value: str, ttl_seconds: int) -> None: ...

    async def close(self) -> None: ...


class MemoryCache:
    name = "memory"

    def __init__(
        self, clock: Callable[[], float] = time.monotonic, max_entries: int = 1000
    ) -> None:
        self._clock = clock
        self._max = max_entries
        self._data: dict[str, tuple[float, str]] = {}

    async def get(self, key: str) -> str | None:
        item = self._data.get(key)
        if item is None:
            return None
        expires, value = item
        if expires <= self._clock():
            del self._data[key]
            return None
        return value

    async def set(self, key: str, value: str, ttl_seconds: int) -> None:
        if ttl_seconds <= 0:
            return
        if len(self._data) >= self._max and key not in self._data:
            oldest = min(self._data, key=lambda k: self._data[k][0])
            del self._data[oldest]
        self._data[key] = (self._clock() + ttl_seconds, value)

    async def close(self) -> None:
        self._data.clear()


class RedisCache:
    """Redis backed cache. If Redis fails at runtime it degrades to an in-memory copy."""

    name = "redis"

    def __init__(self, client: Any, prefix: str = "tools:") -> None:
        self._client = client
        self._prefix = prefix
        self._fallback = MemoryCache()

    async def get(self, key: str) -> str | None:
        try:
            value = await self._client.get(self._prefix + key)
        except Exception as exc:
            logger.warning("redis get failed, using memory: %s", type(exc).__name__)
            return await self._fallback.get(key)
        if value is None:
            return await self._fallback.get(key)
        return str(value)

    async def set(self, key: str, value: str, ttl_seconds: int) -> None:
        if ttl_seconds <= 0:
            return
        try:
            await self._client.set(self._prefix + key, value, ex=ttl_seconds)
        except Exception as exc:
            logger.warning("redis set failed, using memory: %s", type(exc).__name__)
            await self._fallback.set(key, value, ttl_seconds)

    async def close(self) -> None:
        try:
            await self._client.aclose()
        except Exception as exc:
            logger.warning("redis close failed: %s", type(exc).__name__)


async def build_cache(redis_url: str | None) -> Cache:
    """Return a Redis cache if it answers a ping, else a memory cache."""
    if not redis_url:
        return MemoryCache()
    try:
        from redis import asyncio as aioredis

        client = aioredis.from_url(redis_url, decode_responses=True, socket_timeout=2)
        await client.ping()
        return RedisCache(client)
    except Exception as exc:
        logger.warning("redis unavailable, using memory cache: %s", type(exc).__name__)
        return MemoryCache()
