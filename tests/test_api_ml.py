import json

import pandas as pd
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
        fold |= {
            "train_rows": 1,
            "train_period": ["2024-01-01", "2024-06-01"],
            "ensemble_weights": {},
            "validation_period": ["2024-06-01", "2024-07-01"],
        }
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


def test_prospectivo_conta_uma_previsao_por_selecao(client, monkeypatch):
    from src.ml import tracking

    http, path = client
    db = path / "bet_tracker.sqlite"
    card = {
        "id": "c1",
        "game_key": "2026-12-01:AAA:BBB",
        "bet_type": "player",
        "selection": "J1",
        "player_id": 7,
        "team": "AAA",
        "opponent": "BBB",
        "market": "pts",
        "market_label": "Pontos",
        "line": 20.5,
        "projection": 22.0,
        "odds": 1.9,
        "bookmaker": "Casa",
    }
    cards = [
        card | {"side": "Over", "probability": 0.58},
        card | {"side": "Under", "probability": 0.42},
        card | {"side": "Over", "probability": 0.58, "odds": 1.85},  # odd mudou: nova gravação
    ]
    tracking.record_predictions(tracking.predictions_path(db), cards, "2026-12-01", {})
    history = pd.DataFrame({"player_id": [7], "game_date": pd.to_datetime(["2026-12-01"]), "pts": [25.0]})
    tracking.settle_predictions(tracking.predictions_path(db), history, history.iloc[:0], "2026-12-02")
    prospective = http.get("/api/ml/performance").json()["prospective"]
    assert prospective["recorded"] == 3 and prospective["selections"] == 1
    assert prospective["markets"][0]["settled"] == 1 and prospective["markets"][0]["hit_rate"] == 1.0
    market = prospective["markets"][0]
    assert market["source"] == "metodo_atual"  # card sem modelo aprendido

    ml_card = card | {
        "side": "Over",
        "probability": 0.6,
        "line": 22.5,
        "model": {"source": "ml", "selected": "ridge", "version": "v1"},
    }
    tracking.record_predictions(tracking.predictions_path(db), [ml_card], "2026-12-01", {})
    tracking.settle_predictions(tracking.predictions_path(db), history, history.iloc[:0], "2026-12-02")
    prospective = http.get("/api/ml/performance").json()["prospective"]
    assert prospective["selections"] == 2  # outra linha do mesmo jogador: outra seleção
    assert {m["source"] for m in prospective["markets"]} == {"ml", "metodo_atual"}
    assert market["brier_priced"] == pytest.approx((1 - 0.58) ** 2)
    assert market["brier_book"] == pytest.approx((1 - 1 / 1.85) ** 2)  # casa: 1/odd da mesma linha


def test_alarme_so_dispara_quando_o_modelo_perde_da_casa_alem_da_sorte():
    from api.ml import _alert

    def rows(probability, n=200, game=None):
        dates = pd.date_range("2026-11-01", periods=n, freq="h").strftime("%Y-%m-%d")
        outcome = ["WIN", "LOSS"] * (n // 2)
        data = {"game_date": dates, "outcome": outcome, "probability": probability, "odds": 2.0}
        return pd.DataFrame(data | {"game_key": game or [f"g{i // 2}" for i in range(n)]})

    assert _alert(rows(0.9))["alert"]  # 90% numa moeda: muito pior que a casa (50%)
    assert not _alert(rows(0.5))["alert"]  # empata com a casa
    # Quatro jogos, cada um todo certo ou todo errado: 200 linhas, mas só quatro sorteios.
    same_game = rows(0.8, game=[f"g{i // 50}" for i in range(200)])
    same_game["outcome"] = ["WIN"] * 50 + ["LOSS"] * 100 + ["WIN"] * 50
    assert _alert(same_game)["alert_gap"] > 0 and not _alert(same_game)["alert"]
    few = _alert(rows(0.9, n=100))
    assert not few["alert"] and few["alert_gap"] is None  # amostra pequena: sem veredito
