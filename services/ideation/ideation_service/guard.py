"""M12 guards for the idea generator: fetched text is data, and every claim needs its evidence.

Two layers sit between the knowledge base and the ideas:

* EvidenceGuard screens each card text with M12 `/guard/evidence` before the agents use it. Text
  that looks like an instruction to a model is dropped, so it can never become an idea, a feature
  or an objection. Verdicts are cached for the request, so a card is screened once.
* claims_for and apply_claim_results turn the problem statement and the "Handles:" features of an
  idea into claims that cite their evidence, send them to M12 `/claims/check`, and remove what the
  evidence does not support.

A critic that is down raises DependencyError (the API answers 502), so unchecked text is never used.
"""

from __future__ import annotations

import hashlib

from idea_schemas import Evidence

from ideation_service.clients import (
    ClaimIn,
    ClaimResultOut,
    Critic,
    GapItem,
    Retriever,
    SearchHit,
)
from ideation_service.models import ClaimCheck, Draft

FEATURE_PREFIX = "Handles: "


class EvidenceGuard:
    """Screens card texts with the critic. One instance per Discover request."""

    def __init__(self, critic: Critic) -> None:
        self.critic = critic
        self._verdicts: dict[str, bool] = {}
        self.screened = 0
        self.dropped: list[str] = []

    def safe(self, evidence_id: str, text: str) -> bool:
        key = hashlib.sha1(text.encode()).hexdigest()
        if key not in self._verdicts:
            self._verdicts[key] = self.critic.screen_evidence(text)
            self.screened += 1
        ok = self._verdicts[key]
        if not ok and evidence_id not in self.dropped:
            self.dropped.append(evidence_id)
        return ok

    def filter_evidence(self, items: list[Evidence]) -> list[Evidence]:
        return [e for e in items if self.safe(e.evidence_id, e.snippet)]

    def filter_hits(self, hits: list[SearchHit]) -> list[SearchHit]:
        return [
            h for h in hits if self.safe(h.evidence.evidence_id, f"{h.title}\n{h.evidence.snippet}")
        ]


class GuardedRetriever:
    """A Retriever whose results have passed the evidence guard."""

    def __init__(self, inner: Retriever, guard: EvidenceGuard) -> None:
        self._inner = inner
        self._guard = guard

    def search(self, query: str, k: int) -> list[SearchHit]:
        return self._guard.filter_hits(self._inner.search(query, k))

    def ping(self) -> bool:
        return self._inner.ping()


def guard_gap(gap: GapItem, guard: EvidenceGuard) -> GapItem:
    """The gap with poisoned evidence removed. The evidence list may end up empty."""
    return gap.model_copy(update={"evidence": guard.filter_evidence(gap.evidence)})


def claims_for(draft: Draft) -> list[ClaimIn]:
    """The factual claims of an idea: its problem, and each need it says it handles.

    Every claim cites all the evidence the idea cites. "Focus on ..." features are suggestions
    for differentiation, not statements about the evidence, so they are not checked. The figures in
    the description (mentions, launches) come from the analyst (M7), not from card text.
    """
    cited = [*draft.gap_evidence_ids, *draft.extra_evidence_ids]
    claims = [ClaimIn(claim_id="problem", text=draft.problem, evidence_ids=cited)]
    for n, feature in enumerate(draft.idea.core_features, start=1):
        if feature.startswith(FEATURE_PREFIX):
            claims.append(
                ClaimIn(
                    claim_id=f"feature-{n}",
                    text=feature.removeprefix(FEATURE_PREFIX),
                    evidence_ids=cited,
                )
            )
    return claims


def to_checks(claims: list[ClaimIn], results: list[ClaimResultOut]) -> list[ClaimCheck]:
    by_id = {r.claim_id: r for r in results}
    checks = []
    for c in claims:
        r = by_id.get(c.claim_id)
        checks.append(
            ClaimCheck(
                claim_id=c.claim_id,
                text=c.text,
                evidence_ids=c.evidence_ids,
                # A claim the critic did not answer is treated as unsupported, never as fine.
                status=r.status if r else "unsupported",
                reason=r.reason if r else "The critic gave no answer for this claim.",
            )
        )
    return checks
