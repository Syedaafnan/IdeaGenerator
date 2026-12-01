"""Naming niches from their words, and telling launches from mentions and complaints."""

from __future__ import annotations

import math
import re
from collections import Counter

from analyst_service.models import AnalystConfig, CardKind

_WORD = re.compile(r"[a-z][a-z0-9+#.-]{2,}")

STOPWORDS = frozenset(
    [
        "a",
        "about",
        "above",
        "after",
        "again",
        "all",
        "also",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "be",
        "because",
        "been",
        "before",
        "being",
        "below",
        "between",
        "both",
        "but",
        "by",
        "can",
        "could",
        "did",
        "do",
        "does",
        "doing",
        "down",
        "during",
        "each",
        "few",
        "for",
        "from",
        "further",
        "get",
        "got",
        "had",
        "has",
        "have",
        "having",
        "he",
        "her",
        "here",
        "hers",
        "him",
        "his",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "just",
        "like",
        "made",
        "make",
        "many",
        "more",
        "most",
        "much",
        "my",
        "new",
        "no",
        "nor",
        "not",
        "now",
        "of",
        "off",
        "on",
        "once",
        "one",
        "only",
        "or",
        "other",
        "our",
        "out",
        "over",
        "own",
        "really",
        "same",
        "she",
        "should",
        "so",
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
        "to",
        "too",
        "under",
        "until",
        "up",
        "us",
        "use",
        "used",
        "using",
        "very",
        "want",
        "was",
        "we",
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
        "http",
        "https",
        "www",
        "com",
        "org",
        "html",
        "github",
        "hn",
        "show",
        "ask",
        "launch",
        "tell",
        "hacker",
        "news",
        "app",
        "apps",
        "tool",
        "tools",
        "simple",
        "based",
        "open",
        "source",
        "project",
        "version",
        "support",
        "add",
        "added",
        "fix",
        "update",
        "work",
        "works",
        "working",
        "way",
        "ways",
        "need",
        "needs",
        "help",
        "build",
        "built",
        "building",
        "thing",
        "things",
        "people",
        "someone",
        "anyone",
        "something",
        "code",
        "data",
        "file",
        "files",
        "user",
        "users",
        "best",
        "good",
        "better",
        "great",
        "free",
        "time",
        "first",
        "topics",
        "topic",
        "stars",
        "star",
        "forks",
        "fork",
        "repo",
        "repository",
        "license",
    ]
)


def words(text: str) -> list[str]:
    cleaned = (w.strip(".-") for w in _WORD.findall(text.lower()))
    return [w for w in cleaned if len(w) > 2 and w not in STOPWORDS]


def top_terms(docs_by_cluster: dict[int, str], n: int) -> dict[int, list[str]]:
    """Class based TF-IDF: a word scores high when it is frequent in this cluster and rare in
    the others. Each cluster is treated as one big document."""
    counts = {c: Counter(words(doc)) for c, doc in docs_by_cluster.items()}
    total_per_word: Counter[str] = Counter()
    for cnt in counts.values():
        total_per_word.update(cnt)
    avg_len = sum(sum(c.values()) for c in counts.values()) / max(1, len(counts))
    out: dict[int, list[str]] = {}
    for c, cnt in counts.items():
        size = sum(cnt.values()) or 1
        scored = {
            w: (f / size) * math.log(1 + avg_len / total_per_word[w])
            for w, f in cnt.items()
            if f >= 2
        }
        ranked = sorted(scored.items(), key=lambda kv: (-kv[1], kv[0]))
        out[c] = [w for w, _ in ranked[:n]]
    return out


def card_kind(source: str, title: str, cfg: AnalystConfig) -> CardKind:
    """A launch is something somebody built. A mention is somebody asking or complaining."""
    lowered = title.strip().lower()
    if any(lowered.startswith(p) for p in cfg.launch_title_prefixes):
        return "launch"
    if any(lowered.startswith(p) for p in cfg.mention_title_prefixes):
        return "mention"
    if source in cfg.launch_sources:
        return "launch"
    if source in cfg.mention_sources:
        return "mention"
    return "other"


def is_complaint(title: str, text: str, kind: CardKind, cfg: AnalystConfig) -> bool:
    """A mention that states a need or a pain, by simple cue phrases."""
    if kind != "mention":
        return False
    haystack = f"{title}\n{text[:600]}".lower()
    return any(cue in haystack for cue in cfg.complaint_cues)
