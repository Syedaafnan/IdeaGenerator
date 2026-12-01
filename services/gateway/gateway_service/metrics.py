"""Prometheus style counters without a dependency. Exposed at /metrics (and read by the
autoscaler or the dashboard)."""

from __future__ import annotations

import threading
from collections import defaultdict


def _labels(labels: dict[str, str]) -> str:
    inner = ",".join(f'{k}="{v}"' for k, v in sorted(labels.items()))
    return f"{{{inner}}}" if inner else ""


class Metrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._requests: dict[tuple[str, str, int], int] = defaultdict(int)
        self._seconds: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
        self._counters: dict[tuple[str, tuple[tuple[str, str], ...]], int] = defaultdict(int)
        self.in_flight = 0

    def observe(self, method: str, route: str, status: int, seconds: float) -> None:
        with self._lock:
            self._requests[(method, route, status)] += 1
            total = self._seconds[route]
            total[0] += seconds
            total[1] += 1

    def inc(self, name: str, **labels: str) -> None:
        with self._lock:
            self._counters[(name, tuple(sorted(labels.items())))] += 1

    def render(self) -> str:
        lines = [
            "# HELP gateway_requests_total Requests by method, route and status.",
            "# TYPE gateway_requests_total counter",
        ]
        with self._lock:
            for (method, route, status), n in sorted(self._requests.items()):
                lab = _labels({"method": method, "route": route, "status": str(status)})
                lines.append(f"gateway_requests_total{lab} {n}")
            lines += [
                "# HELP gateway_request_seconds Time spent in requests.",
                "# TYPE gateway_request_seconds summary",
            ]
            for route, (total, count) in sorted(self._seconds.items()):
                lines.append(f'gateway_request_seconds_sum{{route="{route}"}} {total:.6f}')
                lines.append(f'gateway_request_seconds_count{{route="{route}"}} {int(count)}')
            for (name, labels), n in sorted(self._counters.items()):
                lines.append(f"{name}_total{_labels(dict(labels))} {n}")
            lines += [
                "# TYPE gateway_requests_in_flight gauge",
                f"gateway_requests_in_flight {self.in_flight}",
            ]
        return "\n".join(lines) + "\n"
