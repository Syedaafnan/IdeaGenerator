"""Token bucket rate limiting, one bucket per domain."""

from __future__ import annotations


class TokenBucket:
    def __init__(self, rate_per_second: float, burst: int, now: float) -> None:
        self.rate = rate_per_second
        self.capacity = float(burst)
        self.tokens = float(burst)
        self.updated = now

    def try_reserve(self, now: float, max_wait: float) -> float | None:
        """Take one token. Return seconds to wait before using it, or None if too long."""
        elapsed = max(0.0, now - self.updated)
        self.tokens = min(self.capacity, self.tokens + elapsed * self.rate)
        self.updated = now
        if self.tokens >= 1.0:
            self.tokens -= 1.0
            return 0.0
        wait = (1.0 - self.tokens) / self.rate
        if wait > max_wait:
            return None
        self.tokens -= 1.0
        return wait

    def retry_after(self) -> float:
        return max(0.0, (1.0 - self.tokens) / self.rate)
