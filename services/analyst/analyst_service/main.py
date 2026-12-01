"""FastAPI app of the Niche and Trend Analyst (M7)."""

from __future__ import annotations

import os
import threading
from collections import Counter
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query

from analyst_service.engine import analyze
from analyst_service.models import (
    Analysis,
    AnalysisMeta,
    AnalystConfig,
    ForCardsRequest,
    Gap,
    MonthPoint,
    Niche,
    NicheFeatures,
    NicheMatch,
    TrendLabel,
)
from analyst_service.sources import CardSource

DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / "config" / "analyst.json"


def load_config(path: str | Path | None = None) -> AnalystConfig:
    target = Path(path or os.environ.get("ANALYST_CONFIG") or DEFAULT_CONFIG)
    return AnalystConfig.model_validate_json(target.read_text(encoding="utf-8"))


def build_default_source() -> CardSource:
    from analyst_service.sources import PgSource

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        raise RuntimeError("DATABASE_URL is required")
    return PgSource(dsn)


class Holder:
    """Keeps the latest analysis. It is computed on first use and again on POST /refresh."""

    def __init__(self, source: CardSource, cfg: AnalystConfig, snapshot: Path | None) -> None:
        self.source = source
        self.cfg = cfg
        self.snapshot = snapshot
        self._lock = threading.Lock()
        self._analysis: Analysis | None = None
        if snapshot and snapshot.exists():
            try:
                loaded = Analysis.model_validate_json(snapshot.read_text(encoding="utf-8"))
                if loaded.meta.config_version == cfg.version:
                    self._analysis = loaded
            except ValueError:
                self._analysis = None

    def get(self) -> Analysis:
        with self._lock:
            if self._analysis is None:
                self._analysis = self._compute()
            return self._analysis

    def refresh(self) -> Analysis:
        with self._lock:
            self._analysis = self._compute()
            return self._analysis

    def _compute(self) -> Analysis:
        result = analyze(self.source.load(), self.cfg)
        if self.snapshot:
            try:
                self.snapshot.parent.mkdir(parents=True, exist_ok=True)
                self.snapshot.write_text(result.model_dump_json(), encoding="utf-8")
            except OSError:
                pass  # a read only volume only costs a recompute after a restart
        return result


def create_app(
    source: CardSource | None = None,
    cfg: AnalystConfig | None = None,
    snapshot: Path | None = None,
) -> FastAPI:
    cfg = cfg or load_config()
    if source is None:
        source = build_default_source()
    if snapshot is None and os.environ.get("ANALYST_SNAPSHOT"):
        snapshot = Path(os.environ["ANALYST_SNAPSHOT"])
    holder = Holder(source, cfg, snapshot)
    app = FastAPI(title="M7 Niche and Trend Analyst")

    def find_niche(analysis: Analysis, niche_id: str) -> Niche:
        for n in analysis.niches:
            if n.niche_id == niche_id:
                return n
        raise HTTPException(status_code=404, detail="niche not found")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready")
    def ready() -> dict[str, str]:
        if not source.ping():
            raise HTTPException(status_code=503, detail="database not reachable")
        return {"status": "ready"}

    @app.get("/analysis")
    def analysis_meta() -> AnalysisMeta:
        return holder.get().meta

    @app.post("/refresh")
    def refresh() -> AnalysisMeta:
        return holder.refresh().meta

    @app.get("/niches")
    def niches(
        label: TrendLabel | None = None,
        source: str | None = None,
        limit: int = Query(default=50, ge=1, le=200),
    ) -> list[Niche]:
        found = holder.get().niches
        if label:
            found = [n for n in found if n.label == label]
        if source:
            found = [n for n in found if source in n.source_mix]
        return found[:limit]

    @app.get("/niches/{niche_id}")
    def niche(niche_id: str) -> Niche:
        return find_niche(holder.get(), niche_id)

    @app.get("/niches/{niche_id}/series")
    def niche_series(niche_id: str) -> list[MonthPoint]:
        analysis = holder.get()
        find_niche(analysis, niche_id)
        return analysis.series[niche_id]

    @app.get("/niches/{niche_id}/features")
    def niche_features(niche_id: str) -> NicheFeatures:
        return find_niche(holder.get(), niche_id).features

    @app.post("/niches/for-cards")
    def niches_for_cards(body: ForCardsRequest) -> list[NicheMatch]:
        """Which niches do these cards (for example retrieval hits from M6) belong to?"""
        analysis = holder.get()
        names = {n.niche_id: n.name for n in analysis.niches}
        counts = Counter(analysis.card_niche[c] for c in body.card_ids if c in analysis.card_niche)
        return [
            NicheMatch(niche_id=nid, name=names[nid], cards=cnt)
            for nid, cnt in counts.most_common()
        ]

    @app.get("/trends")
    def trends() -> dict[str, list[Niche]]:
        """Niches grouped by label: rising, flat, saturated, insufficient_data."""
        grouped: dict[str, list[Niche]] = {
            "rising": [],
            "flat": [],
            "saturated": [],
            "insufficient_data": [],
        }
        for n in holder.get().niches:
            grouped[n.label].append(n)
        grouped["rising"].sort(key=lambda n: -n.trend_growth)
        return grouped

    @app.get("/gaps")
    def gaps(
        niche_id: str | None = None,
        gate_only: bool = False,
        limit: int = Query(default=20, ge=1, le=100),
    ) -> list[Gap]:
        found = holder.get().gaps
        if niche_id:
            found = [g for g in found if g.niche_id == niche_id]
        if gate_only:
            found = [g for g in found if g.meets_evidence_gate]
        return found[:limit]

    return app
