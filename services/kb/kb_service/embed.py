"""Embedders and rerankers. Real models run on CPU through fastembed (ONNX, no GPU needed)."""

from __future__ import annotations

import hashlib
import re
from typing import Protocol

import numpy as np

EMBED_MODEL = "BAAI/bge-small-en-v1.5"
RERANK_MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"
DIM = 384
_WORD = re.compile(r"[a-z0-9]+")


class Embedder(Protocol):
    dim: int

    def embed(self, texts: list[str]) -> np.ndarray: ...


class Reranker(Protocol):
    def score(self, query: str, documents: list[str]) -> list[float]: ...


def card_text(title: str, text: str, limit: int = 1500) -> str:
    """The text we embed and rerank on: title first, then the body, trimmed."""
    return f"{title}\n{text}"[:limit]


class FastEmbedder:
    dim = DIM

    def __init__(self, model: str = EMBED_MODEL) -> None:
        from fastembed import TextEmbedding

        self._model = TextEmbedding(model)

    def embed(self, texts: list[str]) -> np.ndarray:
        vectors = np.array(list(self._model.embed(texts)), dtype=np.float32)
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        return vectors / np.where(norms == 0, 1, norms)


class FastReranker:
    def __init__(self, model: str = RERANK_MODEL) -> None:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        self._model = TextCrossEncoder(model)

    def score(self, query: str, documents: list[str]) -> list[float]:
        return [float(s) for s in self._model.rerank(query, documents)]


class HashEmbedder:
    """Deterministic bag-of-words hashing embedder for tests and the CI retrieval gate."""

    dim = DIM

    def embed(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for row, text in enumerate(texts):
            for word in _WORD.findall(text.lower()):
                digest = hashlib.md5(word.encode()).digest()
                out[row, int.from_bytes(digest[:4], "big") % self.dim] += 1.0
        norms = np.linalg.norm(out, axis=1, keepdims=True)
        return out / np.where(norms == 0, 1, norms)


class OverlapReranker:
    """Word overlap reranker for tests and offline use."""

    def score(self, query: str, documents: list[str]) -> list[float]:
        q = set(_WORD.findall(query.lower()))
        scores: list[float] = []
        for doc in documents:
            d = set(_WORD.findall(doc.lower()))
            scores.append(len(q & d) / (len(q) or 1))
        return scores
