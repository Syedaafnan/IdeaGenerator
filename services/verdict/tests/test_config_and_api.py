from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from idea_schemas import Dimension, Goal, VerdictConfig

from app import config as config_module
from app import main
from app.config import ConfigError, get_config, load_config
from helpers import D, make_request

BUNDLED = Path(__file__).resolve().parents[1] / "config" / "verdict-config.yaml"


@pytest.fixture(autouse=True)
def _fresh_config(monkeypatch):
    monkeypatch.delenv("VERDICT_CONFIG_PATH", raising=False)
    get_config.cache_clear()
    yield
    get_config.cache_clear()


# ---- config loading ------------------------------------------------------


def test_default_config_is_built_in_v1():
    c = load_config()
    assert c.version == "v1"
    assert (c.t_go, c.t_no, c.floor) == (70.0, 50.0, 1.5)


def test_bundled_yaml_matches_the_built_in_default():
    assert load_config(str(BUNDLED)) == VerdictConfig(version="v1")


def test_json_config_is_loaded(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"version": "j1", "t_go": 65}))
    c = load_config(str(p))
    assert c.version == "j1" and c.t_go == 65


def test_yaml_config_changes_weights(tmp_path):
    data = {
        "version": "y2",
        "weights": {
            "startup": {
                d.value: v for d, v in zip(Dimension, [20, 20, 20, 20, 10, 10], strict=True)
            },
        },
    }
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(data))
    c = load_config(str(p))
    assert c.weights[Goal.STARTUP][Dimension.DEMAND] == 20


def test_env_var_selects_the_file(monkeypatch, tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("version: from-env\n")
    monkeypatch.setenv("VERDICT_CONFIG_PATH", str(p))
    get_config.cache_clear()
    assert get_config().version == "from-env"


def test_missing_file_is_a_config_error():
    with pytest.raises(ConfigError):
        load_config("does-not-exist.yaml")


def test_weights_not_adding_to_100_are_rejected(tmp_path):
    bad = {"version": "x", "weights": {"startup": {d.value: 10 for d in Dimension}}}
    p = tmp_path / "bad.yaml"
    p.write_text(yaml.safe_dump(bad))
    with pytest.raises(ConfigError):
        load_config(str(p))


def test_non_mapping_config_is_rejected(tmp_path):
    p = tmp_path / "list.yaml"
    p.write_text("- 1\n- 2\n")
    with pytest.raises(ConfigError):
        load_config(str(p))


# ---- API -----------------------------------------------------------------


@pytest.fixture
def client():
    return TestClient(main.app)


def body(**kw):
    return json.loads(make_request(**kw).model_dump_json())


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_ready_reports_config_version(client):
    r = client.get("/ready")
    assert r.status_code == 200
    assert r.json() == {"status": "ready", "config_version": "v1"}


def test_ready_fails_when_config_cannot_load(client, monkeypatch):
    def boom():
        raise ConfigError("nope")

    monkeypatch.setattr(main, "get_config", boom)
    r = client.get("/ready")
    assert r.status_code == 503


def test_verdict_endpoint_returns_the_worked_example(client):
    r = client.post("/verdict", json=body())
    assert r.status_code == 200
    data = r.json()
    assert data["verdict"] == "GO"
    assert data["score"] == 70.5
    assert data["borderline"] is True
    assert data["config_version"] == "v1"
    assert data["profile_version"] == 3


def test_verdict_endpoint_insufficient_evidence(client):
    r = client.post("/verdict", json=body(sources=1))
    assert r.json()["verdict"] == "INSUFFICIENT EVIDENCE"


def test_whatif_endpoint_returns_a_change(client):
    r = client.post("/whatif", json=body(confidences={D.RISK: 0.5}))
    assert r.status_code == 200
    data = r.json()
    assert data["dimension"] == "competition"
    assert data["to_score"] == 2.5


def test_whatif_endpoint_returns_null_when_nothing_to_change(client):
    all_five = {d: 5.0 for d in D}
    r = client.post("/whatif", json=body(scores=all_five))
    assert r.status_code == 200 and r.json() is None


def test_missing_dimension_is_422(client):
    b = body()
    b["scores"].pop()
    assert client.post("/verdict", json=b).status_code == 422


def test_invalid_body_is_422(client):
    assert client.post("/verdict", json={"idea": {}}).status_code == 422


def test_pinned_config_version_mismatch_is_409(client):
    assert client.post("/verdict", json=body(config_version="v2")).status_code == 409


def test_module_exposes_env_var_name():
    assert config_module.ENV_VAR == "VERDICT_CONFIG_PATH"
