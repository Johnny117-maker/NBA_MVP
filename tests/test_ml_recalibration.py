"""Recalibração do motor nas linhas reais da casa (2º estágio, ajustado nas previsões liquidadas)."""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from src.ml import inference
from tests.test_ml import _boxes
from tests.test_ml_inference import _approved, _game, _nba_history, small_policy  # noqa: F401

DAY = date(2026, 12, 20)


def _memoria(n_por_dia: int, dias: int, verdade, seed: int = 0, mercado: str = "pts") -> pd.DataFrame:
    """Previsões liquidadas do motor: P(over) do modelo `p`, resultado sorteado com `verdade(p, dia)`."""
    rng = np.random.default_rng(seed)
    rows = []
    for d in range(dias):
        game_date = (pd.Timestamp(DAY) - pd.Timedelta(days=dias - d)).date().isoformat()
        for i in range(n_por_dia):
            p = float(rng.uniform(0.2, 0.8))
            over = rng.random() < verdade(p, d)
            side = "Over" if i % 2 else "Under"
            rows.append(
                {
                    "game_key": f"g{d}",
                    "player_id": i,
                    "market": mercado,
                    "line": 10.5,
                    "side": side,
                    "odds": 1.91,
                    "bookmaker": "Bovada",
                    "model": f"ml-{mercado}-ridge",
                    "outcome": "WIN" if over == (side == "Over") else "LOSS",
                    "game_date": game_date,
                    "tipoff": f"{game_date}T23:00Z",
                    "created_at": f"{game_date}T15:00:00+00:00",
                    "probability": p if side == "Over" else 1 - p,
                    "raw_probability": np.nan,
                    "features": "{}",
                }
            )
    return pd.DataFrame(rows)


def _confiante_demais(p, _dia):
    return 0.5 + (p - 0.5) * 0.2  # o modelo exagera: a verdade fica perto de 50%


def test_abaixo_de_300_linhas_nao_aplica():
    sample = inference.real_line_sample(_memoria(40, 7, _confiante_demais), "pts", DAY)
    recal, info = inference.fit_recalibration(sample)
    assert recal is None and info["n"] == 280 and not info["applied"]


def test_aplica_quando_o_modelo_erra_de_forma_sistematica():
    sample = inference.real_line_sample(_memoria(200, 10, _confiante_demais), "pts", DAY)
    recal, info = inference.fit_recalibration(sample)
    assert recal is not None and info["applied"] and info["n"] == 2000
    assert info["brier_after"] < info["brier_before"] and info["test_n"] == 600  # 3 das 10 datas
    assert abs(recal.predict(np.array([0.8]))[0] - 0.5) < 0.15  # puxa para perto de 50%


def test_linhas_do_mesmo_jogo_nao_contam_como_provas_independentes():
    # Um jogador que estoura leva junto todas as linhas dele: 100 linhas por jogo com o mesmo resultado.
    memoria = _memoria(100, 10, _confiante_demais)
    rng = np.random.default_rng(3)
    win = {game: rng.random() < 0.5 for game in memoria["game_key"].unique()}
    memoria["outcome"] = [
        "WIN" if win[g] == (s == "Over") else "LOSS"
        for g, s in zip(memoria["game_key"], memoria["side"], strict=True)
    ]
    sample = inference.real_line_sample(memoria, "pts", DAY)
    assert sample["game_key"].nunique() == 10
    recal, info = inference.fit_recalibration(sample)
    assert recal is None and not info["applied"]


def test_poucas_datas_nao_aplica_mesmo_com_muitas_linhas():
    sample = inference.real_line_sample(_memoria(300, 4, _confiante_demais), "pts", DAY)
    recal, info = inference.fit_recalibration(sample)  # 1.200 linhas, mas só 4 dias de jogos
    assert recal is None and info["dates"] == 4 and not info["applied"]


def test_nao_aplica_se_nao_melhora_nas_datas_recentes():
    # Nas datas antigas a verdade fica longe de 50%; nas recentes, invertida: o ajuste só atrapalha.
    def muda(p, dia):
        return float(np.clip(0.5 + (p - 0.5) * (2.0 if dia < 7 else -1.0), 0.02, 0.98))

    recal, info = inference.fit_recalibration(inference.real_line_sample(_memoria(200, 10, muda), "pts", DAY))
    assert recal is None and not info["applied"]
    assert info["brier_after"] is None or info["brier_after"] >= info["brier_before"]


def test_amostra_sem_o_proprio_dia_sem_futuro_e_sem_depois_do_inicio():
    memoria = _memoria(50, 3, _confiante_demais)
    base = inference.real_line_sample(memoria, "pts", DAY)
    extra = _memoria(50, 1, _confiante_demais, seed=9).assign(game_date=DAY.isoformat(), game_key="hoje")
    futuro = extra.assign(game_date="2026-12-25", game_key="futuro")
    atrasada = memoria.head(5).assign(created_at="2026-12-19T23:30:00+00:00", line=11.5)  # após 23:00Z
    outro = memoria.assign(model="props-media-encolhida-binomial-negativa", line=12.5)
    sem_odd = memoria.assign(odds=np.nan, line=13.5)
    junto = pd.concat([memoria, extra, futuro, atrasada, outro, sem_odd], ignore_index=True)

    def ordena(frame):
        return frame.sort_values(["game_date", "p_over"]).reset_index(drop=True)

    pd.testing.assert_frame_equal(ordena(inference.real_line_sample(junto, "pts", DAY)), ordena(base))
    assert inference.real_line_sample(junto, "reb", DAY).empty


def test_ultima_foto_por_linha_e_under_vira_over():
    memoria = pd.DataFrame(
        {
            "game_key": ["g", "g"],
            "player_id": [1, 1],
            "market": ["pts", "pts"],
            "line": [10.5, 10.5],
            "side": ["Under", "Under"],
            "odds": [1.9, 1.8],
            "model": ["ml-pts-ridge"] * 2,
            "outcome": ["WIN", "WIN"],
            "game_date": ["2026-12-19"] * 2,
            "tipoff": ["2026-12-19T23:00Z"] * 2,
            "created_at": ["2026-12-19T10:00:00+00:00", "2026-12-19T15:00:00+00:00"],
            "probability": [0.6, 0.7],
            "features": ['{"fair_probability": 0.6}', '{"fair_probability": 0.55}'],
            "raw_probability": [None, 0.65],  # recalibrada servida 0,7; a de 1º estágio era 0,65
        }
    )
    sample = inference.real_line_sample(memoria, "pts", DAY)
    assert len(sample) == 1
    assert sample["fair_over"].iloc[0] == pytest.approx(0.45)  # do lado cotado (Under) para o Over
    assert sample["p_over"].iloc[0] == 0.35 and sample["over"].iloc[0] == 0.0  # Under ganhou: não houve over


def test_peso_da_mistura_vai_para_quem_acerta_mais():
    def amostra(certo, dias=6):
        rng = np.random.default_rng(4)
        p, fair = rng.uniform(0.2, 0.8, 1200), rng.uniform(0.2, 0.8, 1200)
        over = (rng.random(1200) < (p if certo == "modelo" else fair)).astype(float)
        dia = np.arange(1200) % dias
        return pd.DataFrame({"game_date": dia, "game_key": dia, "p_over": p, "fair_over": fair, "over": over})

    assert inference.fit_market_weight(amostra("modelo")) > 0.8
    assert inference.fit_market_weight(amostra("mercado")) < 0.2
    assert inference.fit_market_weight(amostra("modelo", dias=4)) is None  # poucas datas
    assert inference.fit_market_weight(amostra("modelo").assign(fair_over=np.nan)) is None  # sem o mercado


def test_projecao_do_dia_aplica_e_muda_a_versao(tmp_path, small_policy):  # noqa: F811
    boxes = _boxes(games=60, seed=2)
    day = (boxes["game_date"].max() + pd.Timedelta(days=2)).date()
    memoria = _memoria(200, 10, _confiante_demais)
    memoria["game_date"] = pd.to_datetime(memoria["game_date"]).sub(pd.Timestamp(DAY) - pd.Timestamp(day))
    memoria["game_date"] = memoria["game_date"].dt.date.astype(str)
    memoria["tipoff"] = None
    args = (boxes, _nba_history(boxes), [_game(day.isoformat())], day, _approved(tmp_path), ["pts"])
    plain = inference.project_day(*args)
    recal = inference.project_day(*args, memoria)
    info = recal["markets"]["pts"]["recalibration"]
    assert info["applied"] and not plain["markets"]["pts"]["recalibration"]["applied"]
    assert recal["markets"]["pts"]["fit"] != plain["markets"]["pts"]["fit"]  # a versão do card muda
    key = next(iter(recal["players"]))
    item = recal["players"][key]
    assert item["base_over"] == plain["players"][key]["over"] and item["over"] != item["base_over"]
    found = inference.lookup(recal, int(key.split("|")[0]), "pts", 5.5)
    assert found["base_over"] == item["base_over"][5] and found["over"] == item["over"][5]
