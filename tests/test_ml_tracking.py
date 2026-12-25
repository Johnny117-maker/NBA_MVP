import json
import sqlite3

import pandas as pd
import pytest

from src.ml import tracking


def _card(**overrides):
    card = {
        "id": "2026-12-01:CHI:CLE|player|1|pts|Over|20.5",
        "type": "priced",
        "bet_type": "player",
        "game_key": "2026-12-01:CHI:CLE",
        "tipoff": "2026-12-02T01:00Z",
        "player_id": 1,
        "selection": "Jogador Um",
        "team": "CLE",
        "opponent": "CHI",
        "market": "pts",
        "market_label": "Pontos",
        "side": "Over",
        "line": 20.5,
        "line_source": "The Odds API",
        "odds": 1.9,
        "bookmaker": "Casa",
        "probability": 0.55,
        "raw_probability": 0.6,
        "projection": 22.0,
        "expected_value": 0.045,
        "edge": 0.024,
        "grade": "Oportunidade moderada",
        "confidence": "Média",
        "profile": {"season_games": 18, "season_mean": 21.0, "last5": 23.0},
        "expected_minutes": 33.0,
        "risks": [],
    }
    card.update(overrides)
    return card


VERSIONS = {"player": "v1", "game": "g1"}


def test_previsao_e_imutavel_e_nao_duplica(tmp_path):
    path = tmp_path / "predictions.sqlite"
    assert tracking.record_predictions(path, [_card()], "2026-12-01", VERSIONS) == 1
    assert tracking.record_predictions(path, [_card()], "2026-12-01", VERSIONS) == 0
    with tracking.connect(path) as connection:
        with pytest.raises(sqlite3.DatabaseError, match="imutáveis"):
            connection.execute("UPDATE predictions SET probability = 0.9")
        with pytest.raises(sqlite3.DatabaseError, match="imutáveis"):
            connection.execute("DELETE FROM predictions")


def test_grava_a_probabilidade_justa_da_casa(tmp_path):
    path = tmp_path / "predictions.sqlite"
    tracking.record_predictions(path, [_card() | {"fair_probability": 0.53}], "2026-12-01", VERSIONS)
    features = json.loads(tracking.load_predictions(path)["features"].iloc[0])
    assert features["fair_probability"] == 0.53


def test_mudanca_de_odd_gera_registro_novo_e_preserva_o_antigo(tmp_path):
    path = tmp_path / "predictions.sqlite"
    tracking.record_predictions(path, [_card()], "2026-12-01", VERSIONS)
    tracking.record_predictions(path, [_card(odds=1.8)], "2026-12-01", VERSIONS)
    tracking.record_predictions(path, [_card()], "2026-12-01", {"player": "v2"})
    frame = tracking.load_predictions(path)
    assert sorted(frame["odds"].tolist()) == [1.8, 1.9, 1.9]
    assert set(frame["model_version"]) == {"v1", "v2"}


def test_leitura_em_andamento_nao_impede_a_gravacao(tmp_path):
    path = tmp_path / "predictions.sqlite"
    tracking.record_predictions(path, [_card(), _card(odds=1.7)], "2026-12-01", VERSIONS)
    with tracking.connect(path) as reader:
        reader.execute("SELECT * FROM predictions").fetchone()  # leitura aberta no meio da tabela
        assert tracking.record_predictions(path, [_card(odds=1.8)], "2026-12-01", VERSIONS) == 1


def test_liquidacao_win_loss_void_e_erro(tmp_path):
    path = tmp_path / "predictions.sqlite"
    cards = [
        _card(),
        _card(id="x-under", side="Under", projection=19.0),
        _card(id="x-ausente", player_id=2, selection="Jogador Dois"),
        _card(id="x-futuro", game_key="2026-12-05:CHI:CLE"),
    ]
    tracking.record_predictions(path, cards[:3], "2026-12-01", VERSIONS)
    tracking.record_predictions(path, cards[3:], "2026-12-05", VERSIONS)
    day = pd.Timestamp("2026-12-01")
    history = pd.DataFrame({"player_id": [1], "game_date": [day], "pts": [25.0]})
    teams = pd.DataFrame({"team": ["CLE"], "game_date": [day], "pts": [110], "opp_pts": [100]})
    assert tracking.settle_predictions(path, history, teams, "2026-12-03") == 3
    assert tracking.settle_predictions(path, history, teams, "2026-12-03") == 0
    frame = tracking.load_predictions(path)
    settled = frame.loc[frame["game_date"].eq("2026-12-01")]
    outcomes = dict(zip(settled["subject"] + settled["side"], settled["outcome"], strict=True))
    assert outcomes == {"Jogador UmOver": "WIN", "Jogador UmUnder": "LOSS", "Jogador DoisOver": "VOID"}
    assert frame.loc[frame["game_date"].eq("2026-12-05"), "status"].eq("pendente").all()
    over = settled.loc[settled["subject"].eq("Jogador Um") & settled["side"].eq("Over")].iloc[0]
    assert over["abs_error"] == pytest.approx(3.0)
    assert over["pct_error"] == pytest.approx(3.0 / 25.0)


def test_liquidacao_diaria_usa_arquivo_ao_lado_do_banco(tmp_path, monkeypatch):
    monkeypatch.delenv("NBA_TRACKER_PATH", raising=False)
    db = tmp_path / "nba.db"
    assert tracking.settle_from_database(db, "2026-12-03") == 0  # sem memória ao lado: nada a fazer
    assert not (tmp_path / "predictions.sqlite").exists()
