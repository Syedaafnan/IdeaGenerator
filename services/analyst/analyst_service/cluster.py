"""Spherical k-means in numpy (cosine distance). Deterministic for a given seed."""

from __future__ import annotations

import numpy as np


def normalize(x: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(x, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    out: np.ndarray = x / norms
    return out


def _init_plus_plus(x: np.ndarray, k: int, rng: np.random.Generator) -> np.ndarray:
    centers = [x[rng.integers(len(x))]]
    for _ in range(1, k):
        sims = x @ np.stack(centers).T
        dist = np.clip(1.0 - sims.max(axis=1), 0.0, None)
        total = dist.sum()
        if total <= 0:
            centers.append(x[rng.integers(len(x))])
            continue
        centers.append(x[rng.choice(len(x), p=dist / total)])
    return np.stack(centers)


def _recenter(x: np.ndarray, labels: np.ndarray, centers: np.ndarray) -> np.ndarray:
    for j in range(len(centers)):
        members = x[labels == j]
        if len(members):
            centers[j] = members.mean(axis=0)
    return normalize(centers)


def kmeans(
    vectors: np.ndarray, k: int, min_size: int, iterations: int, seed: int
) -> tuple[np.ndarray, np.ndarray]:
    """Return (labels, centroids). Clusters smaller than min_size are dissolved into the
    nearest remaining cluster, so every card ends up in a niche of a useful size."""
    n = len(vectors)
    if n == 0:
        return np.zeros(0, dtype=int), np.zeros((0, 0), dtype=np.float32)
    x = normalize(vectors.astype(np.float32))
    k = max(1, min(k, n))
    rng = np.random.default_rng(seed)
    centers = _init_plus_plus(x, k, rng)
    labels = np.full(n, -1, dtype=int)
    for _ in range(iterations):
        new_labels = (x @ centers.T).argmax(axis=1)
        if np.array_equal(new_labels, labels):
            break
        labels = new_labels
        centers = _recenter(x, labels, centers)
    while len(centers) > 1:
        counts = np.bincount(labels, minlength=len(centers))
        smallest = int(counts.argmin())
        if counts[smallest] >= min_size:
            break
        centers = np.delete(centers, smallest, axis=0)
        labels = (x @ centers.T).argmax(axis=1)
        centers = _recenter(x, labels, centers)
    labels = (x @ centers.T).argmax(axis=1)
    return labels, centers
