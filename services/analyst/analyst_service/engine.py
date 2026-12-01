"""The analysis: niches, monthly series, trend labels and market gaps. Plain code, no model."""

from __future__ import annotations

import hashlib
import re
from collections import Counter, defaultdict
from datetime import UTC, datetime

import numpy as np
from idea_schemas import Evidence

from analyst_service.cluster import kmeans
from analyst_service.models import (
    Analysis,
    AnalysisMeta,
    AnalystConfig,
    Gap,
    MonthPoint,
    Niche,
    NicheFeatures,
    TrendLabel,
)
from analyst_service.sources import CardRow
from analyst_service.textutil import card_kind, is_complaint, top_terms

SNIPPET_CHARS = 200


def month_key(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m")


def month_range(end: str, count: int) -> list[str]:
    """The `count` months ending at `end` (YYYY-MM), oldest first."""
    year, month = int(end[:4]), int(end[5:7])
    out: list[str] = []
    for _ in range(count):
        out.append(f"{year:04d}-{month:02d}")
        month -= 1
        if month == 0:
            month, year = 12, year - 1
    return out[::-1]


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "niche"


def data_version(rows: list[CardRow], cfg: AnalystConfig) -> str:
    h = hashlib.sha1(cfg.model_dump_json().encode())
    for card_id in sorted(r.card_id for r in rows):
        h.update(card_id.encode())
    return h.hexdigest()[:12]


def classify_trend(
    r: int, p: int, growth: float, launches: int, mentions: int, cfg: AnalystConfig
) -> tuple[TrendLabel, str]:
    if r + p < cfg.min_window_cards:
        return (
            "insufficient_data",
            f"only {r + p} dated cards in the last {2 * cfg.recent_months} months "
            f"(needs {cfg.min_window_cards})",
        )
    if growth >= cfg.rising_growth and r >= cfg.min_recent_cards:
        return "rising", f"share of new cards grew {growth:.0%} (recent {r}, before {p})"
    share = launches / (launches + mentions) if launches + mentions else 0.0
    if launches >= cfg.saturated_min_launches and share >= cfg.saturated_launch_share:
        return (
            "saturated",
            f"{launches} launches ({share:.0%} of launches and mentions) and no growth",
        )
    return "flat", f"growth {growth:+.0%} (recent {r}, before {p}), not crowded"


def _evidence(row: CardRow) -> Evidence:
    snippet = f"{row.title}. {row.text}".replace("\n", " ")[:SNIPPET_CHARS]
    return Evidence(
        evidence_id=f"ev:{row.card_id}",
        card_id=row.card_id,
        source=row.source,
        platform=row.platform,
        url=row.url,
        snippet=snippet,
        retrieved_at=row.fetched_at,
    )


def _pick_evidence(rows: list[CardRow], complaint: dict[str, bool], limit: int) -> list[CardRow]:
    """Mentions first, complaints before plain mentions, newest first, and spread over sources."""
    ranked = sorted(
        rows,
        key=lambda r: (
            not complaint[r.card_id],
            -(r.published_at.timestamp() if r.published_at else 0.0),
            r.card_id,
        ),
    )
    by_source: dict[str, list[CardRow]] = defaultdict(list)
    for r in ranked:
        by_source[r.source].append(r)
    picked: list[CardRow] = []
    queues = [by_source[s] for s in sorted(by_source)]
    while len(picked) < limit and any(queues):
        for q in queues:
            if q and len(picked) < limit:
                picked.append(q.pop(0))
    return picked


def analyze(rows: list[CardRow], cfg: AnalystConfig, now: datetime | None = None) -> Analysis:
    now = now or datetime.now(UTC)
    version = data_version(rows, cfg)
    warnings: list[str] = []
    if not rows:
        meta = AnalysisMeta(
            analysis_version=version,
            config_version=cfg.version,
            computed_at=now,
            as_of=None,
            n_cards=0,
            n_clustered=0,
            n_niches=0,
            n_dated_cards=0,
            window_start=None,
            window_end=None,
            label_counts={},
            warnings=["no cards in the knowledge base"],
        )
        return Analysis(meta=meta, niches=[], series={}, gaps=[], card_niche={})

    vectors = np.stack([r.embedding for r in rows])
    labels, _ = kmeans(vectors, cfg.k, cfg.min_cluster_size, cfg.kmeans_iterations, cfg.seed)
    kinds = {r.card_id: card_kind(r.source, r.title, cfg) for r in rows}
    complaint = {r.card_id: is_complaint(r.title, r.text, kinds[r.card_id], cfg) for r in rows}

    dated = [r.published_at for r in rows if r.published_at is not None]
    as_of = max(dated) if dated else None
    window_end = month_key(as_of) if as_of else None
    window = month_range(window_end, cfg.window_months) if window_end else []
    recent_months = set(window[-cfg.recent_months :])
    prior_months = set(window[-2 * cfg.recent_months : -cfg.recent_months])
    if not dated:
        warnings.append("no card has a publication date, so no trends can be computed")

    members: dict[int, list[CardRow]] = defaultdict(list)
    for row, label in zip(rows, labels, strict=True):
        members[int(label)].append(row)
    cluster_ids = sorted(members)

    docs = {c: " ".join(f"{r.title} {r.text[:300]}" for r in members[c]) for c in cluster_ids}
    terms = top_terms(docs, cfg.name_terms)

    def count_in(rs: list[CardRow], months: set[str]) -> int:
        return sum(1 for r in rs if r.published_at and month_key(r.published_at) in months)

    total_recent = count_in(rows, recent_months)
    total_prior = count_in(rows, prior_months)
    k_niches = len(cluster_ids)

    niches: list[Niche] = []
    series: dict[str, list[MonthPoint]] = {}
    gaps: list[Gap] = []
    card_niche: dict[str, str] = {}
    used_ids: Counter[str] = Counter()

    for c in cluster_ids:
        rs = members[c]
        name = ", ".join(terms[c]) if terms[c] else f"niche {c}"
        base = slugify(name)
        used_ids[base] += 1
        niche_id = base if used_ids[base] == 1 else f"{base}-{used_ids[base]}"
        for r in rs:
            card_niche[r.card_id] = niche_id

        launches = sum(1 for r in rs if kinds[r.card_id] == "launch")
        mentions = sum(1 for r in rs if kinds[r.card_id] == "mention")
        n_complaints = sum(1 for r in rs if complaint[r.card_id])
        source_mix = dict(sorted(Counter(r.source for r in rs).items()))
        platforms = {r.platform for r in rs}
        purity = max(source_mix.values()) / len(rs)

        per_month: dict[str, list[int]] = {m: [0, 0] for m in window}
        for r in rs:
            if r.published_at is None:
                continue
            m = month_key(r.published_at)
            if m in per_month:
                if kinds[r.card_id] == "launch":
                    per_month[m][0] += 1
                elif kinds[r.card_id] == "mention":
                    per_month[m][1] += 1
        series[niche_id] = [
            MonthPoint(
                month=m,
                launches=v[0],
                mentions=v[1],
                total=sum(1 for r in rs if r.published_at and month_key(r.published_at) == m),
            )
            for m, v in per_month.items()
        ]

        recent = count_in(rs, recent_months)
        prior = count_in(rs, prior_months)
        growth = ((recent + 1) / (total_recent + k_niches)) / (
            (prior + 1) / (total_prior + k_niches)
        ) - 1.0
        label, reason = classify_trend(recent, prior, growth, launches, mentions, cfg)
        features = NicheFeatures(
            n_sources=len(source_mix),
            n_platforms=len(platforms),
            complaint_count=n_complaints,
            trend_growth=round(growth, 4),
        )
        niches.append(
            Niche(
                niche_id=niche_id,
                name=name,
                terms=terms[c],
                size=len(rs),
                launches=launches,
                mentions=mentions,
                complaint_count=n_complaints,
                source_mix=source_mix,
                source_purity=round(purity, 3),
                recent_count=recent,
                prior_count=prior,
                trend_growth=round(growth, 4),
                label=label,
                label_reason=reason,
                features=features,
                example_card_ids=[r.card_id for r in rs[:3]],
            )
        )

        demand = mentions
        if demand >= cfg.gap_min_demand and purity <= cfg.gap_max_source_share:
            mention_rows = [r for r in rs if kinds[r.card_id] == "mention"]
            chosen = _pick_evidence(mention_rows, complaint, cfg.gap_evidence_items)
            breadth = min(1.0, len(source_mix) / cfg.gap_min_sources)
            score = demand / (demand + launches + 5) * breadth
            if label == "rising":
                score += cfg.rising_gap_bonus
            asked = "; ".join(r.title[:80] for r in chosen[:2])
            gaps.append(
                Gap(
                    gap_id=f"gap:{niche_id}",
                    niche_id=niche_id,
                    niche_name=name,
                    summary=(
                        f"{demand} mentions and {launches} launches in {name}. "
                        f"Examples of what people ask: {asked}"
                    ),
                    demand=demand,
                    launches=launches,
                    complaint_count=n_complaints,
                    gap_score=round(min(1.0, score), 4),
                    n_sources=len(source_mix),
                    n_platforms=len(platforms),
                    meets_evidence_gate=(
                        len(source_mix) >= cfg.gap_min_sources
                        and len(platforms) >= cfg.gap_min_platforms
                    ),
                    trend_label=label,
                    trend_growth=round(growth, 4),
                    evidence=[_evidence(r) for r in chosen],
                )
            )

    niches.sort(key=lambda n: (-n.size, n.niche_id))
    gaps.sort(key=lambda g: (-g.gap_score, g.gap_id))
    single = sum(1 for n in niches if n.source_purity > 0.9)
    if single:
        warnings.append(f"{single} of {len(niches)} niches come from a single source (over 90%)")
    undated = len(rows) - len(dated)
    if undated:
        warnings.append(f"{undated} cards have no publication date and are left out of trends")
    meta = AnalysisMeta(
        analysis_version=version,
        config_version=cfg.version,
        computed_at=now,
        as_of=as_of,
        n_cards=len(rows),
        n_clustered=len(card_niche),
        n_niches=len(niches),
        n_dated_cards=len(dated),
        window_start=window[0] if window else None,
        window_end=window_end,
        label_counts=dict(Counter(n.label for n in niches)),
        warnings=warnings,
    )
    return Analysis(meta=meta, niches=niches, series=series, gaps=gaps, card_niche=card_niche)
