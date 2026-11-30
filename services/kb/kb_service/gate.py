"""Concurrency gate for the model heavy work of the knowledge base.

Embedding a query and reranking its candidates run ONNX models. Each run needs a large temporary
buffer, so four searches at once can use several gigabytes more than one search, and the pod is
killed by the memory limit (exit 137). Waiting a little is far cheaper than a restart, so searches
and card uploads (which embed too) go through this gate, one or two at a time.

* KB_MAX_CONCURRENT_SEARCHES: how many may run at once (default 1).
* KB_SEARCH_QUEUE_TIMEOUT_SECONDS: how long a request waits for a slot (default 120). After that
  it is refused with 503 and a Retry-After header, so a pile up cannot grow without limit.

The endpoints are plain functions that run in a thread pool, so the gate is a threading semaphore.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass

DEFAULT_MAX_CONCURRENT = 1
DEFAULT_QUEUE_TIMEOUT = 120.0


class GateBusy(Exception):
    """No slot became free before the queue timeout."""


@dataclass(frozen=True)
class GateSettings:
    max_concurrent: int = DEFAULT_MAX_CONCURRENT
    queue_timeout_seconds: float = DEFAULT_QUEUE_TIMEOUT

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> GateSettings:
        env = os.environ if env is None else env

        def number(name: str, default: float) -> float:
            raw = (env.get(name) or "").strip()
            if not raw:
                return default
            try:
                value = float(raw)
            except ValueError as exc:
                raise RuntimeError(f"{name} must be a number, got {raw!r}") from exc
            return value

        limit = int(number("KB_MAX_CONCURRENT_SEARCHES", DEFAULT_MAX_CONCURRENT))
        if limit < 1:
            raise RuntimeError("KB_MAX_CONCURRENT_SEARCHES must be at least 1")
        timeout = number("KB_SEARCH_QUEUE_TIMEOUT_SECONDS", DEFAULT_QUEUE_TIMEOUT)
        if timeout <= 0:
            raise RuntimeError("KB_SEARCH_QUEUE_TIMEOUT_SECONDS must be above 0")
        return cls(limit, timeout)


class SearchGate:
    def __init__(self, settings: GateSettings | None = None) -> None:
        self.settings = settings or GateSettings()
        self._slots = threading.BoundedSemaphore(self.settings.max_concurrent)
        self._lock = threading.Lock()
        self._in_flight = 0
        self._waiting = 0
        self.peak_in_flight = 0
        self.refused = 0

    @property
    def in_flight(self) -> int:
        return self._in_flight

    @property
    def waiting(self) -> int:
        return self._waiting

    @contextmanager
    def slot(self) -> Iterator[None]:
        with self._lock:
            self._waiting += 1
        got = self._slots.acquire(timeout=self.settings.queue_timeout_seconds)
        with self._lock:
            self._waiting -= 1
            if not got:
                self.refused += 1
                raise GateBusy(
                    f"{self.settings.max_concurrent} search(es) already running and the queue "
                    f"wait of {self.settings.queue_timeout_seconds:g} s is over"
                )
            self._in_flight += 1
            self.peak_in_flight = max(self.peak_in_flight, self._in_flight)
        try:
            yield
        finally:
            with self._lock:
                self._in_flight -= 1
            self._slots.release()
