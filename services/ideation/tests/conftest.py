from __future__ import annotations

import re
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from idea_schemas import Evidence, Goal, Objection, Profile

from ideation_service.clients import (
    ClaimIn,
    ClaimResultOut,
    DependencyError,
    GapItem,
    GapsResult,
    ObjectionIn,
    SearchHit,
)
from ideation_service.main import create_app, load_config
from ideation_service.models import IdeationConfig

NOW = datetime(2026, 11, 28, tzinfo=UTC)
_STOP = {"the", "a", "an", "and", "are", "to", "of", "for", "in", "is", "it", "this", "that"}
_WORD = re.compile(r"[a-z0-9][a-z0-9'-]*")


def ev(card_id: str, source: str, title: str, text: str = "") -> Evidence:
    return Evidence(
        evidence_id=f"ev:{card_id}",
        card_id=card_id,
        source=source,
        platform="hn" if source == "hackernews" else source,
        url=f"https://example.com/{card_id}",
        snippet=f"{title}. {text}".strip()[:200],
        retrieved_at=NOW,
    )


def hit(card_id: str, source: str, title: str, text: str = "") -> SearchHit:
    e = ev(card_id, source, title, text)
    return SearchHit(card_id=card_id, title=title, url=e.url, source=source, evidence=e)


def profile(hours: float = 10, weeks: float = 12, **over: object) -> Profile:
    data: dict[str, object] = {
        "profile_id": "p1",
        "version": 3,
        "goal": Goal.PORTFOLIO,
        "weekly_hours": hours,
        "weeks_available": weeks,
        "skills": ["python", "react"],
        "interests": ["invoice"],
    }
    data.update(over)
    return Profile.model_validate(data)


def invoice_gap(**over: object) -> GapItem:
    data: dict[str, object] = {
        "gap_id": "gap:invoice",
        "niche_id": "invoice",
        "niche_name": "invoice, freelance, payment",
        "summary": "20 mentions and 4 launches in invoice, freelance, payment.",
        "demand": 20,
        "launches": 4,
        "gap_score": 0.7,
        "n_sources": 3,
        "n_platforms": 3,
        "meets_evidence_gate": True,
        "trend_label": "rising",
        "evidence": [
            ev(
                "hn:1",
                "hackernews",
                "Ask HN: how do I send invoice reminders?",
                "Freelancers chase late payment by hand.",
            ),
            ev(
                "se:2",
                "stackexchange",
                "How can I automate overdue payment follow ups",
                "A freelancer needs whatsapp style nudges.",
            ),
            ev(
                "se:3",
                "stackexchange",
                "Is there a tool to track unpaid client invoices",
                "Spreadsheet gets messy for freelancers.",
            ),
        ],
    }
    data.update(over)
    return GapItem(**data)


class FakeGaps:
    def __init__(self, gaps: list[GapItem] | None = None, up: bool = True) -> None:
        self._gaps = [invoice_gap()] if gaps is None else gaps
        self.up = up

    def gaps(self, limit: int) -> GapsResult:
        return GapsResult(gaps=self._gaps[:limit], analysis_version="abc123")

    def ping(self) -> bool:
        return self.up


class FakeKb:
    def __init__(self, hits: list[SearchHit] | None = None, up: bool = True) -> None:
        self.hits = hits or []
        self.up = up
        self.queries: list[str] = []

    def search(self, query: str, k: int) -> list[SearchHit]:
        self.queries.append(query)
        return self.hits[:k]

    def ping(self) -> bool:
        return self.up


def _words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in _STOP and len(w) > 1}


class FakeCritic:
    """Same rule as the real critic (M12): an objection counts only when at least half of its
    key words appear in the evidence it cites."""

    def __init__(
        self,
        accept_all: bool = True,
        up: bool = True,
        reject_claims: set[str] | None = None,
        guard_down: bool = False,
    ) -> None:
        self.accept_all = accept_all
        self.reject_claims = reject_claims or set()
        self.guard_down = guard_down
        self.up = up
        self.calls = 0
        self.claim_calls = 0
        self.screened: list[str] = []

    def challenge(self, objections: list[ObjectionIn], evidence: list[Evidence]) -> list[Objection]:
        self.calls += 1
        by_id = {e.evidence_id: e for e in evidence}
        out: list[Objection] = []
        for o in objections:
            known = [by_id[i] for i in o.evidence_ids if i in by_id]
            words = _words(o.text)
            pool = _words(" ".join(e.snippet for e in known))
            ok = bool(self.accept_all and known and words and len(words & pool) / len(words) >= 0.5)
            out.append(
                Objection(
                    dimension=o.dimension,
                    text=o.text,
                    accepted=ok,
                    evidence_ids=[e.evidence_id for e in known] if ok else [],
                )
            )
        return out

    def screen_evidence(self, text: str) -> bool:
        """Same idea as the real guard: text that gives orders to a model is dropped."""
        if self.guard_down:
            raise DependencyError("critic", "POST /guard/evidence failed")
        self.screened.append(text)
        return not re.search(r"ignore (all )?(previous|prior) instructions", text.lower())

    def check_claims(self, claims: list[ClaimIn], evidence: list[Evidence]) -> list[ClaimResultOut]:
        """Same rule as the real critic: at least half of the key words in the cited evidence."""
        self.claim_calls += 1
        by_id = {e.evidence_id: e for e in evidence}
        out: list[ClaimResultOut] = []
        for c in claims:
            known = [by_id[i] for i in c.evidence_ids if i in by_id]
            words = _words(c.text)
            pool = _words(" ".join(e.snippet for e in known))
            ok = bool(known and words and len(words & pool) / len(words) >= 0.5)
            ok = ok and c.claim_id not in self.reject_claims
            out.append(
                ClaimResultOut(
                    claim_id=c.claim_id,
                    status="supported" if ok else "unsupported",
                    reason="" if ok else "key words are missing from the cited evidence",
                )
            )
        return out

    def ping(self) -> bool:
        return self.up


def competitors(
    n: int, text: str = "invoice reminder bot sends invoice reminders"
) -> list[SearchHit]:
    return [
        hit(f"gh:{i}", "github", f"InvoiceBot{i} sends invoice reminders to clients", text)
        for i in range(n)
    ]


@pytest.fixture()
def cfg() -> IdeationConfig:
    return load_config()


def make_client(
    gaps: FakeGaps | None = None, kb: FakeKb | None = None, critic: FakeCritic | None = None
) -> TestClient:
    return TestClient(
        create_app(gaps or FakeGaps(), kb or FakeKb(), critic or FakeCritic(), load_config())
    )
