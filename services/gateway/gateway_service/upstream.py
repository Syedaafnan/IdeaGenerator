"""A thin client for one internal service. Errors from the service below 500 (login failed,
not found, invalid input) are passed on unchanged so the UI can show them. A service that is
down or fails (5xx) becomes 502, and a timeout becomes 504."""

from __future__ import annotations

from typing import Any

import httpx


class UpstreamError(Exception):
    def __init__(self, name: str, status: int, detail: str) -> None:
        super().__init__(f"{name}: {detail}")
        self.name = name
        self.status = status
        self.detail = detail


class Upstream:
    def __init__(
        self,
        name: str,
        base_url: str,
        timeout: float = 20.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.name = name
        self.client = client or httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout)

    def request(
        self,
        method: str,
        path: str,
        *,
        token: str | None = None,
        params: dict[str, Any] | None = None,
        json: Any = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> tuple[int, Any]:
        merged = dict(headers or {})
        if token:
            merged["Authorization"] = f"Bearer {token}"
        try:
            response = self.client.request(
                method, path, params=params, json=json, headers=merged, timeout=timeout
            )
        except httpx.TimeoutException as exc:
            raise UpstreamError(self.name, 504, f"{method} {path} timed out") from exc
        except httpx.HTTPError as exc:
            raise UpstreamError(self.name, 502, f"{method} {path} failed: {exc}") from exc
        if response.status_code >= 500:
            raise UpstreamError(self.name, 502, f"{method} {path} returned {response.status_code}")
        try:
            body: Any = response.json() if response.content else None
        except ValueError:
            body = {"detail": response.text[:500]}
        return response.status_code, body

    def ping(self) -> bool:
        try:
            return bool(self.client.get("/health").status_code == 200)
        except httpx.HTTPError:
            return False
