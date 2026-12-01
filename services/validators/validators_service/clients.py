"""HTTP clients for the other modules. Everything goes over HTTP with the shared schemas."""

from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import UTC, datetime
from typing import Any

import httpx
from idea_schemas import DimensionScore, Evidence


class ServiceError(RuntimeError):
    """A downstream module could not serve the request."""


class KBClient:
    def __init__(self, client: httpx.AsyncClient, base_url: str) -> None:
        self._client = client
        self._base = base_url.rstrip("/")
        # The knowledge base reranks with ONNX and four searches at once made the pod die
        # (found on the cluster), so searches go one at a time. They take about 1 s each.
        self._gate = asyncio.Semaphore(1)

    async def search(
        self,
        query: str,
        k: int = 8,
        min_rerank_score: float | None = None,
        platforms: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        body: dict[str, Any] = {"query": query[:500], "k": k, "mode": "hybrid"}
        if platforms:
            body["filters"] = {"platforms": platforms}
        if min_rerank_score is not None:
            body["min_rerank_score"] = min_rerank_score
        try:
            async with self._gate:
                resp = await self._client.post(f"{self._base}/search", json=body)
            resp.raise_for_status()
            return list(resp.json()["hits"])
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise ServiceError(f"knowledge base: {type(exc).__name__}") from exc


class ScorerClient:
    def __init__(self, client: httpx.AsyncClient, base_url: str) -> None:
        self._client = client
        self._base = base_url.rstrip("/")

    async def score(self, body: dict[str, Any]) -> tuple[DimensionScore, str, float]:
        try:
            resp = await self._client.post(f"{self._base}/score", json=body, timeout=180.0)
            resp.raise_for_status()
            data = resp.json()
            return (
                DimensionScore.model_validate(data["score"]),
                str(data.get("served_by", "")),
                float(data.get("cost_usd", 0.0)),
            )
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise ServiceError(f"scorer: {type(exc).__name__}") from exc


class TraceClient:
    """Best effort: a trace that cannot be sent must never break a validation."""

    def __init__(self, client: httpx.AsyncClient, base_url: str | None) -> None:
        self._client = client
        self._base = base_url.rstrip("/") if base_url else None

    async def emit(
        self,
        run_id: str,
        step_id: str,
        agent: str,
        kind: str,
        started: datetime,
        latency_ms: int,
        summary: str,
        evidence_ids: list[str],
        error: str | None = None,
        payload: dict[str, Any] | None = None,
        cost_usd: float = 0.0,
    ) -> None:
        if not self._base:
            return
        body = {
            "run_id": run_id,
            "step_id": step_id,
            "agent": agent,
            "kind": kind,
            "input_hash": hashlib.sha256(
                json.dumps(payload or {}, sort_keys=True, default=str).encode()
            ).hexdigest(),
            "output_summary": summary[:300],
            "evidence_ids": evidence_ids,
            "latency_ms": latency_ms,
            "cost_usd": cost_usd,
            "error": error,
            "started_at": started.astimezone(UTC).isoformat(),
            "input": payload,
        }
        try:
            await self._client.post(f"{self._base}/traces", json=body, timeout=5.0)
        except httpx.HTTPError:
            return


def parse_evidence(hits: list[dict[str, Any]]) -> list[Evidence]:
    return [Evidence.model_validate(h["evidence"]) for h in hits]
