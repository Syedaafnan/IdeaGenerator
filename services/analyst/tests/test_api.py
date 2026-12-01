from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from analyst_service.main import create_app, load_config
from analyst_service.models import AnalystConfig
from analyst_service.sources import CardRow, MemorySource


def invoice_id(client: TestClient) -> str:
    found = [n for n in client.get("/niches").json() if "invoice" in n["terms"]]
    return str(found[0]["niche_id"])


def test_health_and_ready(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json() == {"status": "ready"}


def test_ready_fails_when_database_is_down(cfg: AnalystConfig) -> None:
    class Down:
        def load(self) -> list[CardRow]:
            raise RuntimeError("down")

        def ping(self) -> bool:
            return False

    assert TestClient(create_app(Down(), cfg)).get("/ready").status_code == 503


def test_analysis_meta(client: TestClient) -> None:
    meta = client.get("/analysis").json()
    assert meta["n_niches"] == 3
    assert meta["config_version"] == "analyst-config@v1"
    assert len(meta["analysis_version"]) == 12


def test_niches_list_and_filters(client: TestClient) -> None:
    everything = client.get("/niches").json()
    assert [n["size"] for n in everything] == sorted((n["size"] for n in everything), reverse=True)
    rising = client.get("/niches", params={"label": "rising"}).json()
    assert len(rising) == 1 and "invoice" in rising[0]["terms"]
    assert len(client.get("/niches", params={"limit": 2}).json()) == 2
    from_github = client.get("/niches", params={"source": "github"}).json()
    assert from_github and all("github" in n["source_mix"] for n in from_github)
    assert client.get("/niches", params={"label": "nonsense"}).status_code == 422


def test_niche_detail_series_and_features(client: TestClient) -> None:
    nid = invoice_id(client)
    detail = client.get(f"/niches/{nid}").json()
    assert detail["label"] == "rising"
    series = client.get(f"/niches/{nid}/series").json()
    assert len(series) == 24 and series[-1]["month"] == "2026-11"
    features = client.get(f"/niches/{nid}/features").json()
    assert set(features) == {"n_sources", "n_platforms", "complaint_count", "trend_growth"}
    assert features["n_sources"] == 3
    for path in ("", "/series", "/features"):
        assert client.get(f"/niches/missing{path}").status_code == 404


def test_trends_grouped_by_label(client: TestClient) -> None:
    grouped = client.get("/trends").json()
    assert set(grouped) == {"rising", "flat", "saturated", "insufficient_data"}
    assert len(grouped["rising"]) == 1 and len(grouped["saturated"]) == 1


def test_gaps_endpoint(client: TestClient) -> None:
    gaps = client.get("/gaps").json()
    assert len(gaps) == 1
    assert gaps[0]["evidence"] and gaps[0]["evidence"][0]["evidence_id"].startswith("ev:")
    assert client.get("/gaps", params={"gate_only": True}).json() == gaps
    assert client.get("/gaps", params={"niche_id": "other"}).json() == []
    assert client.get("/gaps", params={"limit": 0}).status_code == 422


def test_niches_for_cards(client: TestClient, rows: list[CardRow]) -> None:
    ids = [r.card_id for r in rows[:3]] + ["unknown:1"]
    matches = client.post("/niches/for-cards", json={"card_ids": ids}).json()
    assert matches[0]["cards"] == 3 and "invoice" in matches[0]["name"]
    assert client.post("/niches/for-cards", json={"card_ids": []}).status_code == 422
    assert client.post("/niches/for-cards", json={"card_ids": ["x:1"]}).json() == []


def test_refresh_sees_new_cards(rows: list[CardRow], cfg: AnalystConfig) -> None:
    source = MemorySource(rows[:-5])
    client = TestClient(create_app(source, cfg))
    before = client.get("/analysis").json()
    source._rows.extend(rows[-5:])
    assert client.get("/analysis").json() == before  # cached until asked
    after = client.post("/refresh").json()
    assert after["n_cards"] == before["n_cards"] + 5
    assert after["analysis_version"] != before["analysis_version"]


def test_snapshot_survives_a_restart(
    rows: list[CardRow], cfg: AnalystConfig, tmp_path: Path
) -> None:
    snap = tmp_path / "analysis.json"
    first = TestClient(create_app(MemorySource(rows), cfg, snapshot=snap))
    meta = first.get("/analysis").json()
    assert snap.exists()

    class NoLoad:
        def load(self) -> list[CardRow]:
            raise AssertionError("must not recompute")

        def ping(self) -> bool:
            return True

    second = TestClient(create_app(NoLoad(), cfg, snapshot=snap))
    assert second.get("/analysis").json() == meta


def test_snapshot_from_another_config_is_ignored(
    rows: list[CardRow], cfg: AnalystConfig, tmp_path: Path
) -> None:
    snap = tmp_path / "analysis.json"
    TestClient(create_app(MemorySource(rows), cfg, snapshot=snap)).get("/analysis")
    newer = AnalystConfig(**{**cfg.model_dump(), "version": "analyst-config@v2"})
    meta = TestClient(create_app(MemorySource(rows), newer, snapshot=snap)).get("/analysis").json()
    assert meta["config_version"] == "analyst-config@v2"


def test_corrupt_snapshot_is_ignored(
    rows: list[CardRow], cfg: AnalystConfig, tmp_path: Path
) -> None:
    snap = tmp_path / "analysis.json"
    snap.write_text("{not json", encoding="utf-8")
    client = TestClient(create_app(MemorySource(rows), cfg, snapshot=snap))
    assert client.get("/analysis").json()["n_cards"] == len(rows)


def test_default_config_file_is_valid() -> None:
    cfg = load_config()
    assert cfg.version.startswith("analyst-config@")
    assert cfg.gap_min_sources == 3 and cfg.gap_min_platforms == 2


@pytest.mark.parametrize("bad", [{"k": 0}, {"gap_max_source_share": 0}, {"recent_months": 0}])
def test_config_rejects_bad_values(bad: dict[str, int]) -> None:
    with pytest.raises(ValueError):
        AnalystConfig(**{**load_config().model_dump(), **bad})
