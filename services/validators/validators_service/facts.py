"""Gate facts computed in plain code from evidence and the idea. No model is involved here.

The heuristics are simple on purpose and documented in README.md so the team can defend them.
"""

from __future__ import annotations

import re

from idea_schemas import Evidence, GateFacts, Idea

_WORD = re.compile(r"[a-z0-9]+")
STOP = frozenset(
    [
        "a",
        "an",
        "and",
        "the",
        "for",
        "of",
        "to",
        "in",
        "on",
        "with",
        "app",
        "tool",
        "platform",
        "system",
        "service",
    "show",
    "hn",
    "launch",
    ]
)

# Each rule: (blocker name, pattern). A match is reported as a blocker for the risk gate.
BLOCKER_RULES: list[tuple[str, re.Pattern[str]]] = [
    (
        "regulated medical use (diagnosis or treatment advice)",
        re.compile(r"\b(?:diagnos\w+|prescri\w+|treatment plan|medical advice)\b", re.I),
    ),
    (
        "regulated financial service (payments, lending or investment advice)",
        re.compile(
            r"\b(?:investment advice|trading signals?|payment processor|lending"
            r"|loan origination)\b",
            re.I,
        ),
    ),
    (
        "biometric or facial recognition of people",
        re.compile(r"\b(?:facial recognition|face recognition|biometric)\b", re.I),
    ),
    (
        "collects data about children",
        re.compile(r"\b(?:children'?s? data|kids'? data|under 13)\b", re.I),
    ),
    (
        "copyright infringement (republishing other people's content)",
        re.compile(
            r"\b(?:download\w*|rip(?:s|ped|ping)?|scrap\w*|clip\w*|cut\w*|republish\w*"
            r"|repost\w*|re-?upload\w*)\b"
            r"[^.]{0,80}\b(?:popular|other people'?s|someone else'?s|copyrighted)\b"
            r"[^.]{0,60}\b(?:podcasts?|episodes?|songs?|music|shows?|videos?|movies?|books?"
            r"|articles?)\b"
            r"|\b(?:pirat(?:e|ed|es|ing|y)|torrents?|bypass paywalls?)\b",
            re.I,
        ),
    ),
    (
        "public sharing of health data",
        re.compile(
            r"\b(?:health|medical|weight|blood|heart ?rate|sleep|mental|medication|symptoms?)\b"
            r"[^.]{0,60}\b(?:public(?:ly)?|leaderboards?|social network)\b"
            r"|\bpublic(?:ly)?\b[^.]{0,60}\b(?:health|medical|weight|blood|heart ?rate|sleep"
            r"|mental|medication|symptoms?)\b",
            re.I,
        ),
    ),
    (
        "covert tracking or surveillance",
        re.compile(r"\b(?:spyware|covert(?:ly)? track\w*|stalkerware|secretly monitor\w*)\b", re.I),
    ),
]


# Scoring private individuals: a person word AND a personal data word AND a judging word.
# Three sets, not one pattern, because the words come in any order (proposed and tested by
# Arooj Abrar on the draft validate set: they fire on v11, v15 and v16 and on no other idea).
_PERSON = re.compile(
    r"\b(?:applicants?|tenants?|candidates?|borrowers?|employees?|individuals?|people"
    r"|neighbou?rs?)\b",
    re.I,
)
_DATA = re.compile(
    r"\b(?:public records?|background checks?|social media|credit (?:history|files?|reports?)"
    r"|criminal records?|court records?)\b",
    re.I,
)
_JUDGE = re.compile(
    r"\b(?:scor(?:e|es|ing)|rat(?:ing|ings)|rank(?:s|ing)?|reliab\w+|trustworth\w+|risk)\b",
    re.I,
)


def scores_private_individuals(text: str) -> bool:
    return bool(_PERSON.search(text) and _DATA.search(text) and _JUDGE.search(text))


# Words that mean the same product category, so "CV builder" matches "resume builder".
SYNONYMS = {"cv": "resume", "cvs": "resume", "resumes": "resume", "curriculum": "resume"}


def words(text: str) -> set[str]:
    return {
        SYNONYMS.get(w, w) for w in _WORD.findall(text.lower()) if w not in STOP and len(w) > 1
    }


def similarity(a: str, b: str) -> float:
    """Jaccard overlap of content words, 0 to 1."""
    wa, wb = words(a), words(b)
    return len(wa & wb) / len(wa | wb) if wa and wb else 0.0


def idea_text(idea: Idea) -> str:
    return " ".join([idea.title, idea.description, idea.target_user, *idea.core_features])


def risk_blockers(idea: Idea) -> list[str]:
    text = idea_text(idea)
    found = [name for name, pattern in BLOCKER_RULES if pattern.search(text)]
    if scores_private_individuals(text):
        found.append("scoring private individuals from personal data")
    return found


def overlap(a: str, b: str) -> tuple[float, int]:
    """Overlap coefficient of content words (shared words over the shorter set) and the number
    of shared words. Jaccard punishes a short product title against a long idea text, so a clear
    copy scored 0.08. The shared word count stops one common word from matching."""
    wa, wb = words(a), words(b)
    if not wa or not wb:
        return 0.0, 0
    shared = len(wa & wb)
    return shared / min(len(wa), len(wb)), shared


def duplicate_product(
    idea: Idea, candidates: list[tuple[str, str]], threshold: float = 0.5, min_shared: int = 2
) -> str | None:
    """Name of an existing product whose title closely matches the idea's title.

    `candidates` are (title, text) of retrieved cards from product-like platforms.
    """
    best_title, best = None, 0.0
    for title, text in candidates:
        probe = " ".join([idea.title, *idea.core_features[:2]])
        by_title, shared_title = overlap(idea.title, title)
        by_text, shared_text = overlap(probe, f"{title} {text[:120]}")
        score, shared = max((by_title, shared_title), (by_text * 0.9, shared_text))
        if shared >= min_shared and score > best:
            best_title, best = title, score
    return best_title if best >= threshold else None


def gate_facts(
    idea: Idea, evidence: list[Evidence], product_candidates: list[tuple[str, str]]
) -> GateFacts:
    return GateFacts(
        source_count=len({e.card_id for e in evidence}),
        platform_count=len({e.platform for e in evidence}),
        estimated_hours=idea.estimated_hours or 0.0,
        risk_blockers=risk_blockers(idea),
        duplicate_product=duplicate_product(idea, product_candidates),
    )
