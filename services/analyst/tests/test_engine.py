from __future__ import annotations

import numpy as np

from analyst_service.cluster import kmeans
from analyst_service.engine import analyze, classify_trend, data_version, month_range, slugify
from analyst_service.models import Analysis, AnalystConfig
from analyst_service.sources import CardRow, parse_vector
from analyst_service.textutil import card_kind, is_complaint, top_terms, words

from .conftest import make_rows, small_config


def niche_with(analysis: Analysis, word: str) -> str:
    return next(n.niche_id for n in analysis.niches if word in n.terms)


def test_month_range_crosses_year_boundary() -> None:
    assert month_range("2026-02", 4) == ["2025-11", "2025-12", "2026-01", "2026-02"]
    assert month_range("2026-11", 1) == ["2026-11"]


def test_slugify() -> None:
    assert slugify("Invoice, Freelance & Pay!") == "invoice-freelance-pay"
    assert slugify("???") == "niche"


def test_parse_vector() -> None:
    assert parse_vector("[0.5,-1,2.25]").tolist() == [0.5, -1.0, 2.25]


def test_kmeans_recovers_topics_and_is_deterministic(rows: list[CardRow]) -> None:
    vectors = np.stack([r.embedding for r in rows])
    a, _ = kmeans(vectors, 3, 5, 50, 7)
    b, _ = kmeans(vectors, 3, 5, 50, 7)
    assert a.tolist() == b.tolist()
    # cards of one topic share one label: topic A is the first 24 rows, B the next 14
    assert len(set(a[:24])) == 1
    assert len(set(a[24:38])) == 1
    assert len(set(a[38:])) == 1
    assert len({a[0], a[24], a[38]}) == 3


def test_kmeans_dissolves_tiny_clusters() -> None:
    rng = np.random.default_rng(0)
    vectors = np.vstack([rng.normal(1, 0.01, (30, 4)), rng.normal(-1, 0.01, (2, 4))])
    labels, centers = kmeans(vectors, 5, 10, 30, 1)
    assert len(centers) <= 2
    assert np.bincount(labels).min() >= 10 or len(centers) == 1


def test_kmeans_empty_and_k_larger_than_cards() -> None:
    labels, _ = kmeans(np.zeros((0, 4)), 3, 1, 5, 0)
    assert len(labels) == 0
    labels, centers = kmeans(np.eye(3, 4), 10, 1, 5, 0)
    assert len(labels) == 3 and len(centers) <= 3


def test_card_kind_and_complaints(cfg: AnalystConfig) -> None:
    assert card_kind("hackernews", "Show HN: a thing", cfg) == "launch"
    assert card_kind("hackernews", "Launch HN: Acme (YC S26)", cfg) == "launch"
    assert card_kind("hackernews", "Ask HN: what do you use?", cfg) == "mention"
    assert card_kind("github", "some-repo", cfg) == "launch"
    assert card_kind("stackexchange", "How to do X", cfg) == "mention"
    assert card_kind("hackernews", "Algorithmic auditors are exposing fraud", cfg) == "other"
    assert is_complaint("How do I export?", "", "mention", cfg)
    assert is_complaint("Billing", "this is so frustrating", "mention", cfg)
    assert not is_complaint("Show HN: how do I", "", "launch", cfg)
    assert not is_complaint("Nice weather", "nothing here", "mention", cfg)


def test_words_drop_stopwords_and_short_tokens() -> None:
    assert words("The Stars: 15144 and the invoice app") == ["invoice"]


def test_top_terms_prefers_distinctive_words() -> None:
    docs = {0: "invoice invoice payment payment tool", 1: "habit habit streak streak tool"}
    terms = top_terms(docs, 2)
    assert terms[0][0] in {"invoice", "payment"}
    assert "habit" in terms[1]
    assert "invoice" not in terms[1]


def test_classify_trend_labels(cfg: AnalystConfig) -> None:
    assert classify_trend(1, 2, 0.1, 0, 0, cfg)[0] == "insufficient_data"
    assert classify_trend(10, 4, 0.9, 0, 5, cfg)[0] == "rising"
    # growth is high but too few recent cards: not rising
    assert classify_trend(2, 6, 0.9, 0, 0, cfg)[0] == "flat"
    assert classify_trend(7, 7, 0.0, 12, 2, cfg)[0] == "saturated"
    # many launches but fewer than half of launches and mentions
    assert classify_trend(7, 7, 0.0, 12, 30, cfg)[0] == "flat"
    label, reason = classify_trend(7, 7, 0.0, 0, 0, cfg)
    assert label == "flat" and reason


def test_analysis_names_and_labels(rows: list[CardRow], cfg: AnalystConfig) -> None:
    analysis = analyze(rows, cfg)
    assert analysis.meta.n_niches == 3
    assert analysis.meta.n_cards == analysis.meta.n_clustered == len(rows)
    inv = next(n for n in analysis.niches if "invoice" in n.terms)
    habit = next(n for n in analysis.niches if "habit" in n.terms)
    sql = next(n for n in analysis.niches if "sql" in n.terms)
    assert inv.label == "rising" and inv.trend_growth > 0.3
    assert habit.label == "saturated"
    assert sql.label == "flat"
    assert inv.features.n_sources == 3 and inv.features.n_platforms == 3
    assert inv.features.trend_growth == inv.trend_growth
    assert inv.launches == 4 and inv.mentions == 20
    assert analysis.meta.label_counts == {"rising": 1, "saturated": 1, "flat": 1}


def test_series_is_monthly_over_the_window(rows: list[CardRow], cfg: AnalystConfig) -> None:
    analysis = analyze(rows, cfg)
    assert analysis.meta.window_end == "2026-11"
    assert analysis.meta.window_start == "2024-12"
    inv_id = niche_with(analysis, "invoice")
    points = analysis.series[inv_id]
    assert len(points) == cfg.window_months
    assert points[-1].month == "2026-11"
    assert sum(p.total for p in points) == 24
    assert all(p.total >= p.launches + p.mentions for p in points)


def test_gap_has_evidence_ids_and_passes_the_gate(rows: list[CardRow], cfg: AnalystConfig) -> None:
    analysis = analyze(rows, cfg)
    assert len(analysis.gaps) == 1  # the sql niche is one source, the habit niche has no demand
    gap = analysis.gaps[0]
    assert gap.niche_id == niche_with(analysis, "invoice")
    assert gap.meets_evidence_gate and gap.n_sources == 3 and gap.n_platforms == 3
    assert gap.trend_label == "rising"
    assert 0 < gap.gap_score <= 1
    assert 1 <= len(gap.evidence) <= cfg.gap_evidence_items
    card_ids = {r.card_id for r in rows}
    for ev in gap.evidence:
        assert ev.evidence_id == f"ev:{ev.card_id}"
        assert ev.card_id in card_ids
    # evidence is spread over sources, not five cards from the same one
    assert len({ev.source for ev in gap.evidence}) >= 2


def test_single_source_niche_never_becomes_a_gap(rows: list[CardRow]) -> None:
    analysis = analyze(rows, small_config(gap_min_demand=1))
    sql_id = niche_with(analysis, "sql")
    assert all(g.niche_id != sql_id for g in analysis.gaps)
    assert any("single source" in w for w in analysis.meta.warnings)


def test_gate_flag_false_when_sources_missing(rows: list[CardRow]) -> None:
    analysis = analyze(rows, small_config(gap_min_sources=4))
    assert analysis.gaps and not analysis.gaps[0].meets_evidence_gate


def test_insufficient_data_instead_of_a_guess(rows: list[CardRow]) -> None:
    analysis = analyze(rows, small_config(min_window_cards=500))
    assert {n.label for n in analysis.niches} == {"insufficient_data"}


def test_same_input_same_output_and_version(rows: list[CardRow], cfg: AnalystConfig) -> None:
    a, b = analyze(rows, cfg), analyze(make_rows(), cfg)
    assert a.niches == b.niches and a.gaps == b.gaps and a.series == b.series
    assert a.meta.analysis_version == b.meta.analysis_version == data_version(rows, cfg)
    assert data_version(rows[:-1], cfg) != data_version(rows, cfg)
    assert a.meta.config_version == cfg.version


def test_empty_and_undated_cards(rows: list[CardRow], cfg: AnalystConfig) -> None:
    empty = analyze([], cfg)
    assert empty.niches == [] and empty.meta.warnings
    undated = [CardRow(**{**r.__dict__, "published_at": None}) for r in rows]
    analysis = analyze(undated, cfg)
    assert analysis.meta.window_end is None
    assert {n.label for n in analysis.niches} == {"insufficient_data"}
    assert any("no publication date" in w for w in analysis.meta.warnings)
