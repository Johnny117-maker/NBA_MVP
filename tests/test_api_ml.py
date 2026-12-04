import json

import pytest
from fastapi.testclient import TestClient

from api.main import app
from src.ml import registry
from tests.test_ml import _error_rows, _gate_rows


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("NBA_ML_DIR", str(tmp_path))
    monkeypatch.setenv("NBA_TRACKER_PATH", str(tmp_path / "bet_tracker.sqlite"))
    return TestClient(app), tmp_path


def test_rotas_ml_sem_experimento(client):
    http, _ = client
    assert http.get("/api/ml/performance").json()["available"] is False
    assert http.get("/api/ml/errors").json()["available"] is False


def test_rotas_ml_com_experimento(client):
    http, path = client
    report, rows = _gate_rows(gain=0.10)
    extra = _error_rows(b2b_bias=2.0, folds=5, n=1500)
    rows = rows.join(extra.drop(columns=[c for c in extra if c in rows]))
    rows["game_date"] = extra["game_date"]
    for fold in report["folds"]:
        fold |= {"train_rows": 1, "train_period": ["2024-01-01", "2024-06-01"], "ensemble_weights": {},
                 "validation_period": ["2024-06-01", "2024-07-01"]}  # fmt: skip
        for m in fold["test"].values():
            m |= {"rmse": m["mae"] * 1.3, "bias": 0.0}
        brier = fold["probability"]["metodo_atual"]["constant"]["brier"]
        fold["probability"]["metodo_atual"] |= {"calibrated": {"brier": brier}}
    rows.to_parquet(path / "test_predictions.parquet")
    payload = {
        "created_at": "2026-12-03T00:00:00",
        "data": {"first_day": "2024-01-01", "last_day": "2025-12-01", "rows": len(rows), "seasons": [2025]},
        "features": ["pts_mean10"],
        "folds": [],
        "markets": [report],
    }
    (path / "report.json").write_text(json.dumps(payload), encoding="utf-8")
    registry.register_experiment(path / "registry.sqlite", payload, rows)
    perf = http.get("/api/ml/performance").json()
    assert perf["available"] and perf["markets"][0]["market"] == "pts"
    assert perf["models"][0]["status"] == "producao"
    assert perf["prospective"]["recorded"] == 0
    found = http.get("/api/ml/errors").json()
    assert found["available"] and found["segments"] and "drift" in found
