"""Hybrid retrieval: vector plus full text, rank fusion, optional rerank, citations."""

from __future__ import annotations

from idea_schemas import Card, Evidence

from kb_service.config import SearchConfig
from kb_service.embed import Embedder, Reranker, card_text
from kb_service.models import Filters, Hit, Mode, SearchRequest, SearchResponse
from kb_service.store import Store

RRF_K = 60
CANDIDATES = 4  # fetch this many times k from each list before fusing
SNIPPET_CHARS = 300


def rrf(rankings: list[list[str]], k: int = RRF_K) -> dict[str, float]:
    """Reciprocal rank fusion. Each list contributes 1 / (k + rank)."""
    fused: dict[str, float] = {}
    for ranking in rankings:
        for rank, card_id in enumerate(ranking, start=1):
            fused[card_id] = fused.get(card_id, 0.0) + 1.0 / (k + rank)
    return fused


def evidence_for(card: Card) -> Evidence:
    return Evidence(
        evidence_id=f"ev:{card.card_id}",
        card_id=card.card_id,
        source=card.source,
        platform=card.platform,
        url=card.url,
        snippet=card.text[:SNIPPET_CHARS],
        retrieved_at=card.fetched_at,
    )


class Retriever:
    def __init__(
        self,
        store: Store,
        embedder: Embedder,
        reranker: Reranker | None,
        config: SearchConfig | None = None,
    ) -> None:
        self.store = store
        self.embedder = embedder
        self.reranker = reranker
        self.config = config or SearchConfig.from_env()

    def search(self, req: SearchRequest) -> SearchResponse:
        pool = max(req.k * CANDIDATES, 20)
        vec_pairs, txt_pairs = self._lists(req.query, pool, req.mode, req.filters)
        vec_ids = [cid for cid, _ in vec_pairs]
        txt_ids = [cid for cid, _ in txt_pairs]
        vec_score = dict(vec_pairs)
        vec_rank = {cid: i for i, cid in enumerate(vec_ids, start=1)}
        txt_rank = {cid: i for i, cid in enumerate(txt_ids, start=1)}
        fused = rrf([ids for ids in (vec_ids, txt_ids) if ids])
        ordered = sorted(fused, key=lambda cid: (-fused[cid], cid))
        cards = self.store.get_many(ordered[:pool])
        ordered = [cid for cid in ordered if cid in cards]

        rerank_scores: dict[str, float] = {}
        reranked = False
        if req.rerank and self.reranker and ordered:
            docs = [card_text(cards[cid].title, cards[cid].text) for cid in ordered]
            for cid, score in zip(ordered, self.reranker.score(req.query, docs), strict=True):
                rerank_scores[cid] = score
            ordered.sort(key=lambda cid: (-rerank_scores[cid], cid))
            reranked = True

        ordered, dropped, floor = self._apply_floor(
            req, ordered, vec_score, rerank_scores, reranked
        )

        hits = [
            Hit(
                card_id=cid,
                title=cards[cid].title,
                snippet=cards[cid].text[:SNIPPET_CHARS],
                url=cards[cid].url,
                source=cards[cid].source,
                platform=cards[cid].platform,
                niche=cards[cid].niche,
                published_at=cards[cid].published_at,
                score=rerank_scores.get(cid, fused[cid]),
                vector_rank=vec_rank.get(cid),
                text_rank=txt_rank.get(cid),
                rerank_score=rerank_scores.get(cid),
                vector_score=vec_score.get(cid),
                evidence=evidence_for(cards[cid]),
            )
            for cid in ordered[: req.k]
        ]
        return SearchResponse(
            query=req.query,
            mode=req.mode,
            reranked=reranked,
            count=len(hits),
            hits=hits,
            dropped_below_floor=dropped,
            floor=floor,
        )

    def _apply_floor(
        self,
        req: SearchRequest,
        ordered: list[str],
        vec_score: dict[str, float],
        rerank_scores: dict[str, float],
        reranked: bool,
    ) -> tuple[list[str], int, dict[str, float] | None]:
        """Drop candidates that are not close enough to the query to count as evidence.

        Reranked results are judged by the cross encoder score, which is the stronger signal.
        Others are judged by the vector cosine. Text only search without rerank has no
        comparable absolute score, so no floor applies there.
        """
        if not req.apply_floor:
            return ordered, 0, None
        if reranked:
            limit = (
                req.min_rerank_score
                if req.min_rerank_score is not None
                else self.config.min_rerank_score
            )
            kept = [cid for cid in ordered if rerank_scores[cid] >= limit]
            return kept, len(ordered) - len(kept), {"min_rerank_score": limit}
        if req.mode in ("vector", "hybrid"):
            limit = (
                req.min_vector_score
                if req.min_vector_score is not None
                else self.config.min_vector_score
            )
            kept = [cid for cid in ordered if vec_score.get(cid, float("-inf")) >= limit]
            return kept, len(ordered) - len(kept), {"min_vector_score": limit}
        return ordered, 0, None

    def _lists(
        self, query: str, pool: int, mode: Mode, filters: Filters
    ) -> tuple[list[tuple[str, float]], list[tuple[str, float]]]:
        vec_pairs: list[tuple[str, float]] = []
        txt_pairs: list[tuple[str, float]] = []
        if mode in ("vector", "hybrid"):
            vector = self.embedder.embed([query])[0]
            vec_pairs = self.store.vector_search(vector, pool, filters)
        if mode in ("text", "hybrid"):
            txt_pairs = self.store.text_search(query, pool, filters)
        return vec_pairs, txt_pairs
