"""Clients for the other modules. M8 reaches M7 (gaps), M6 (search) and M12 (critic) over HTTP.

Each one is a small protocol so tests can use fakes. A dependency that is down raises
DependencyError, and the API answers 502 instead of inventing ideas without evidence.
"""

from __future__ import annotations

from typing import Any, Protocol

import httpx
from idea_schemas import Evidence, Objection
from pydantic import BaseModel, Field


class DependencyError(RuntimeError):
    def __init__(self, name: str, detail: str) -> None:
        super().__init__(f"{name}: {detail}")
        self.name = name


class GapItem(BaseModel):
    """The part of an M7 gap that M8 uses."""

    gap_id: str
    niche_id: str
    niche_name: str
    summary: str
    demand: int
    launches: int
    gap_score: float
    n_sources: int
    n_platforms: int
    meets_evidence_gate: bool
    trend_label: str
    evidence: list[Evidence]


class GapsResult(BaseModel):
    gaps: list[GapItem]
    analysis_version: str | None = None


class SearchHit(BaseModel):
    card_id: str
    title: str
    url: str
    source: str
    evidence: Evidence


class ObjectionIn(BaseModel):
    dimension: str
    text: str
    evidence_ids: list[str] = Field(default_factory=list)


class ClaimIn(BaseModel):
    claim_id: str
    text: str
    evidence_ids: list[str] = Field(default_factory=list)


class ClaimResultOut(BaseModel):
    claim_id: str
    status: str  # supported, unsupported, no_evidence or unknown_evidence
    reason: str = ""


class GapSource(Protocol):
    def gaps(self, limit: int) -> GapsResult: ...

    def ping(self) -> bool: ...


class Retriever(Protocol):
    def search(self, query: str, k: int) -> list[SearchHit]: ...

    def ping(self) -> bool: ...


class Critic(Protocol):
    def challenge(
        self, objections: list[ObjectionIn], evidence: list[Evidence]
    ) -> list[Objection]: ...

    def screen_evidence(self, text: str) -> bool:
        """Second injection layer. False means the text must be dropped from the evidence."""
        ...

    def check_claims(
        self, claims: list[ClaimIn], evidence: list[Evidence]
    ) -> list[ClaimResultOut]: ...

    def ping(self) -> bool: ...


class _Http:
    name = "service"

    def __init__(self, base_url: str, timeout: float = 20.0, client: httpx.Client | None = None):
        self._client = client or httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout)

    def _call(self, method: str, path: str, **kw: Any) -> Any:
        try:
            response = self._client.request(method, path, **kw)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise DependencyError(self.name, f"{method} {path} failed: {exc}") from exc

    def ping(self) -> bool:
        try:
            return bool(self._client.get("/health").status_code == 200)
        except httpx.HTTPError:
            return False


class AnalystClient(_Http):
    name = "analyst"

    def gaps(self, limit: int) -> GapsResult:
        found = self._call("GET", "/gaps", params={"gate_only": True, "limit": limit})
        meta = self._call("GET", "/analysis")
        return GapsResult(
            gaps=[GapItem.model_validate(g) for g in found],
            analysis_version=meta.get("analysis_version"),
        )


class KbClient(_Http):
    name = "knowledge base"

    def search(self, query: str, k: int) -> list[SearchHit]:
        body = {"query": query[:500], "k": k, "mode": "hybrid", "rerank": True}
        data = self._call("POST", "/search", json=body)
        return [SearchHit.model_validate(h) for h in data["hits"]]


class CriticClient(_Http):
    name = "critic"

    def challenge(self, objections: list[ObjectionIn], evidence: list[Evidence]) -> list[Objection]:
        if not objections:
            return []
        body = {
            "objections": [o.model_dump() for o in objections],
            "evidence": [e.model_dump(mode="json") for e in evidence],
        }
        data = self._call("POST", "/challenge", json=body)
        return [Objection.model_validate(o) for o in data["objections"]]

    def screen_evidence(self, text: str) -> bool:
        data = self._call("POST", "/guard/evidence", json={"text": text})
        return bool(data["decision"] != "block")

    def check_claims(self, claims: list[ClaimIn], evidence: list[Evidence]) -> list[ClaimResultOut]:
        if not claims:
            return []
        body = {
            "claims": [c.model_dump() for c in claims],
            "evidence": [e.model_dump(mode="json") for e in evidence],
        }
        data = self._call("POST", "/claims/check", json=body)
        return [ClaimResultOut.model_validate(r) for r in data["results"]]
