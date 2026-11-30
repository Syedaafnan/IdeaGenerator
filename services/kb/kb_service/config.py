"""Search settings of the knowledge base, read from environment variables.

The relevance floor decides when a retrieved card is too far from the query to count as evidence.
Without it, a nearest neighbour search always returns k cards, even for a niche that has no cards,
so the evidence gate downstream could never say "not enough evidence".

Two signals are used, because they measure different things:

* vector cosine (0 to 1, BAAI/bge-small-en-v1.5): used when the results are not reranked.
* cross encoder score (a logit, roughly -11 for unrelated to +9 for a direct answer,
  Xenova/ms-marco-MiniLM-L-6-v2): used when the results are reranked. It is the stronger signal.

CALIBRATION (2026-11-29, eval/relevance_calibration.py on the 5028 card snapshot, 24 retrieval
queries and the 30 draft ideas of eval/validate_set.yaml, each as a demand style and a competition
style query, best 10 vector candidates reranked):

* The vector cosine does not separate relevant from irrelevant. Queries about niches with no cards
  reach 0.79, real queries start at 0.65. Its default only removes obvious garbage.
* The cross encoder separates better. At a floor of -7, 1 of 7 thin evidence ideas (demand style
  query) still keeps 3 cards, against 6 of 8 clear GO ideas and 88 percent of the retrieval
  queries. At -6 the thin group drops to 0 but only 3 of 8 clear GO ideas keep 3 cards.
* The query shape matters (see services/kb/README.md and docs/code-review-findings.md). A long
  description in the users' own words keeps cards at -7. A bare idea title keeps few cards at -7
  but separates real from thin ideas at -9 (send min_rerank_score in the request). A keyword
  string with a feature list does worst.

The numbers rest on a draft idea set and on queries of one shape, so treat the defaults as measured
but not final. Overrides without a code change: KB_MIN_VECTOR_SCORE, KB_MIN_RERANK_SCORE.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

DEFAULT_MIN_VECTOR_SCORE = 0.60
DEFAULT_MIN_RERANK_SCORE = -7.0


@dataclass(frozen=True)
class SearchConfig:
    min_vector_score: float = DEFAULT_MIN_VECTOR_SCORE
    min_rerank_score: float = DEFAULT_MIN_RERANK_SCORE

    @classmethod
    def from_env(cls) -> SearchConfig:
        def number(name: str, default: float) -> float:
            raw = os.environ.get(name)
            if raw is None or raw.strip() == "":
                return default
            try:
                return float(raw)
            except ValueError as exc:
                raise RuntimeError(f"{name} must be a number, got {raw!r}") from exc

        return cls(
            min_vector_score=number("KB_MIN_VECTOR_SCORE", DEFAULT_MIN_VECTOR_SCORE),
            min_rerank_score=number("KB_MIN_RERANK_SCORE", DEFAULT_MIN_RERANK_SCORE),
        )

    @classmethod
    def disabled(cls) -> SearchConfig:
        """No floor at all. For tests and for measuring retrieval without the floor."""
        return cls(min_vector_score=float("-inf"), min_rerank_score=float("-inf"))
