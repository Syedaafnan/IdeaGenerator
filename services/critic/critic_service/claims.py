"""Claim check: a claim is supported only if its cited evidence says it.

The check is deterministic: content words of the claim must be found in the cited evidence,
and every number in the claim must appear there too. No evidence means no support.
"""

from __future__ import annotations

import re
from typing import Literal

from idea_schemas import Dimension, Evidence, Objection
from pydantic import BaseModel, Field

STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "been",
        "but",
        "by",
        "can",
        "for",
        "from",
        "has",
        "have",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "that",
        "the",
        "their",
        "there",
        "these",
        "this",
        "to",
        "was",
        "were",
        "will",
        "with",
        "they",
        "them",
        "we",
        "you",
        "i",
        "not",
        "no",
        "more",
        "most",
        "many",
        "much",
        "very",
        "also",
        "than",
        "then",
        "so",
        "if",
        "when",
        "which",
        "who",
        "what",
    ]
)
_WORD = re.compile(r"[a-z0-9][a-z0-9'-]*")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
SUPPORT_THRESHOLD = 0.5

Status = Literal["supported", "unsupported", "no_evidence", "unknown_evidence"]


class Claim(BaseModel):
    claim_id: str
    text: str = Field(min_length=1, max_length=1000)
    evidence_ids: list[str] = Field(default_factory=list)


class ClaimResult(BaseModel):
    claim_id: str
    status: Status
    overlap: float
    missing_numbers: list[str] = Field(default_factory=list)
    supporting_evidence_ids: list[str] = Field(default_factory=list)
    unknown_evidence_ids: list[str] = Field(default_factory=list)
    reason: str


def content_words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in STOPWORDS and len(w) > 1}


def numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in _NUMBER.findall(text)}


def check_claim(claim: Claim, evidence: dict[str, Evidence]) -> ClaimResult:
    if not claim.evidence_ids:
        return ClaimResult(
            claim_id=claim.claim_id,
            status="no_evidence",
            overlap=0.0,
            reason="The claim cites no evidence, so it is not supported.",
        )
    unknown = [e for e in claim.evidence_ids if e not in evidence]
    known = [evidence[e] for e in claim.evidence_ids if e in evidence]
    if not known:
        return ClaimResult(
            claim_id=claim.claim_id,
            status="unknown_evidence",
            overlap=0.0,
            unknown_evidence_ids=unknown,
            reason="None of the cited evidence ids exist.",
        )
    words = content_words(claim.text)
    pool_text = " ".join(e.snippet for e in known)
    pool_words = content_words(pool_text)
    overlap = len(words & pool_words) / len(words) if words else 0.0
    missing = sorted(numbers(claim.text) - numbers(pool_text))
    supporting = [
        e.evidence_id
        for e in known
        if words and len(words & content_words(e.snippet)) / len(words) > 0
    ]
    supported = overlap >= SUPPORT_THRESHOLD and not missing
    if supported:
        reason = f"{overlap:.0%} of the claim's key words appear in the cited evidence."
    elif missing:
        reason = f"The numbers {missing} in the claim do not appear in the cited evidence."
    else:
        reason = f"Only {overlap:.0%} of the claim's key words appear in the cited evidence."
    return ClaimResult(
        claim_id=claim.claim_id,
        status="supported" if supported else "unsupported",
        overlap=round(overlap, 3),
        missing_numbers=missing,
        supporting_evidence_ids=supporting if supported else [],
        unknown_evidence_ids=unknown,
        reason=reason,
    )


class ObjectionIn(BaseModel):
    dimension: Dimension
    text: str = Field(min_length=1, max_length=1000)
    evidence_ids: list[str] = Field(default_factory=list)


def check_objection(obj: ObjectionIn, evidence: dict[str, Evidence]) -> Objection:
    """An objection counts only when its own evidence supports it. Otherwise it is discarded."""
    result = check_claim(
        Claim(claim_id="objection", text=obj.text, evidence_ids=obj.evidence_ids), evidence
    )
    accepted = result.status == "supported"
    return Objection(
        dimension=obj.dimension,
        text=obj.text,
        accepted=accepted,
        evidence_ids=result.supporting_evidence_ids if accepted else [],
    )
