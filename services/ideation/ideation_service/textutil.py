"""Small text helpers: turning a question into a problem, keywords, roles and risk cues."""

from __future__ import annotations

import re
from collections import Counter

_WORD = re.compile(r"[a-z][a-z0-9+#-]*")
_PREFIX = re.compile(r"^(ask|tell|show|launch) hn:\s*", re.IGNORECASE)
_OPENER = re.compile(
    r"^(how (do|can|should|would|could) (i|we|you|one)( even)?|how to|is there (a|an|any)"
    r"( way to| tool (to|for)| app (to|for))?|what(?:'s| is) the best way to|looking for"
    r"|any (tools?|apps?|libraries|ways?) (for|to)|can (i|we|you)|why (does|is|do))\s+",
    re.IGNORECASE,
)

STOPWORDS = frozenset(
    [
        "about",
        "above",
        "after",
        "again",
        "all",
        "also",
        "and",
        "any",
        "are",
        "because",
        "been",
        "before",
        "being",
        "between",
        "both",
        "but",
        "can",
        "could",
        "did",
        "does",
        "doing",
        "down",
        "during",
        "each",
        "few",
        "for",
        "from",
        "further",
        "had",
        "has",
        "have",
        "having",
        "her",
        "here",
        "him",
        "his",
        "how",
        "into",
        "its",
        "just",
        "like",
        "made",
        "make",
        "many",
        "more",
        "most",
        "much",
        "not",
        "now",
        "off",
        "once",
        "only",
        "other",
        "our",
        "out",
        "over",
        "own",
        "same",
        "she",
        "should",
        "some",
        "such",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "through",
        "too",
        "under",
        "until",
        "very",
        "want",
        "was",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "why",
        "will",
        "with",
        "would",
        "you",
        "your",
        "use",
        "used",
        "using",
        "need",
        "needs",
        "help",
        "new",
        "get",
        "got",
        "way",
        "ways",
        "thing",
        "things",
        "something",
        "anyone",
        "someone",
        "people",
        "app",
        "apps",
        "tool",
        "tools",
        "best",
        "good",
        "better",
        "always",
        "never",
        "every",
        "still",
        "really",
        "maybe",
        "since",
        "even",
        "ever",
        "anything",
        "everything",
        "without",
        "another",
        "other",
        "others",
    ]
)

RISK_CUES = (
    "privacy",
    "gdpr",
    "hipaa",
    "medical",
    "patient",
    "credit card",
    "children",
    "lawsuit",
    "legal",
    "tax",
    "security",
    "breach",
    "scam",
)

ROLES = {
    "freelancer": "freelancers",
    "developer": "developers",
    "student": "students",
    "teacher": "teachers",
    "parent": "parents",
    "landlord": "landlords",
    "tenant": "tenants",
    "founder": "founders",
    "designer": "designers",
    "manager": "managers",
    "owner": "small business owners",
    "patient": "patients",
    "traveler": "travelers",
    "job seeker": "job seekers",
    "family": "families",
}


def keywords(text: str, min_len: int = 4) -> list[str]:
    seen: dict[str, None] = {}
    for w in _WORD.findall(text.lower()):
        if len(w) >= min_len and w not in STOPWORDS:
            seen.setdefault(w)
    return list(seen)


def first_sentence(snippet: str) -> str:
    """The M7 evidence snippet starts with the card title, then a full stop and the text."""
    head = snippet.split(". ", 1)[0]
    return head.strip()


def problem_phrase(title: str, limit: int = 90) -> str:
    """Turn a card title such as 'Ask HN: how do I send invoice reminders?' into
    'send invoice reminders'."""
    text = _PREFIX.sub("", title.strip())
    text = _OPENER.sub("", text).strip().rstrip("?.! ")
    if len(text) < 8:
        text = _PREFIX.sub("", title.strip()).rstrip("?.! ")
    return text[:limit].strip()


def likely_role(texts: list[str]) -> str | None:
    counts: Counter[str] = Counter()
    for text in texts:
        low = text.lower()
        for singular, plural in ROLES.items():
            if singular in low:
                counts[plural] += 1
    return counts.most_common(1)[0][0] if counts else None


def risk_sentence(text: str) -> str | None:
    low = text.lower()
    if any(cue in low for cue in RISK_CUES):
        return text.strip()[:160]
    return None


def overlap(idea_keywords: list[str], text: str, min_len: int = 4) -> float:
    """Share of the idea keywords that the text also contains."""
    if not idea_keywords:
        return 0.0
    other = set(keywords(text, min_len))
    return sum(1 for k in idea_keywords if k in other) / len(idea_keywords)


def kind_of(source: str, title: str) -> str:
    """launch (somebody built it) or mention (somebody asked or complained)."""
    low = title.strip().lower()
    if low.startswith(("show hn", "launch hn")) or source == "github":
        return "launch"
    return "mention"
