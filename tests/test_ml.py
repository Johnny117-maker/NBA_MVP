import json
import sqlite3

import numpy as np
import pandas as pd
import pytest

from src.betting.markets import player_market_prior
from src.ml import calibration as cal
from src.ml import errors, registry
from src.ml.features import LATE_FEATURES, build_features, production_features


def _boxes(games: int = 40, seed: int = 1) -> pd.DataFrame:
    """Dois times, três jogadores cada, duas temporadas, com ausências e números aleatórios."""
    rng = np.random.default_rng(seed)
    rows = []
    start = pd.Timestamp("2024-10-20")
    for g in range(games):
        season = 2025 if g < games // 2 else 2026
        day = start + pd.Timedelta(days=2 * g + (200 if season == 2026 else 0))
        home_team = "AAA" if g % 2 else "BBB"
        for team, opponent in (("AAA", "BBB"), ("BBB", "AAA")):
            for k in range(3):
                pid = (1 if team == "AAA" else 4) + k
                played = not (pid == 2 and 10 <= g <= 13)  # jogador 2 perde 4 jogos
                minutes = float(rng.integers(12, 38)) if played else 0.0
                pts = float(rng.poisson(minutes * 0.5)) if played else np.nan
                rows.append({
                    "game_id": 1000 + g, "season": season, "season_type": 2, "player_id": pid,
                    "player_name": f"J{pid}", "position": ["G", "F", "C"][k], "game_date": day,
                    "team": team, "opponent": opponent, "home": int(team == home_team), "starter": int(k < 2),
                    "playoffs": 0, "minutes": minutes, "played": played, "reason": "" if played else "INJURY",
                    "pts": pts, "reb": float(rng.poisson(5)) if played else np.nan,
                    "ast": float(rng.poisson(3)) if played else np.nan, "stl": 1.0 if played else np.nan,
                    "blk": 0.0 if played else np.nan, "tov": 2.0 if played else np.nan,
                    "fg3m": float(rng.poisson(1)) if played else np.nan, "fg3a": 4.0, "fgm": 5.0,
                    "fga": 11.0, "ftm": 2.0, "fta": 3.0, "oreb": 1.0, "dreb": 3.0,
                    "team_score": 100 + g % 7, "opp_score": 98 + g % 5,
                })  # fmt: skip
    frame = pd.DataFrame(rows)
    frame["pra"] = frame["pts"] + frame["reb"] + frame["ast"]
    frame["margin"] = frame["team_score"] - frame["opp_score"]
    return frame


def test_variaveis_nao_usam_o_futuro_nem_o_proprio_resultado():
    boxes = _boxes()
    base, features = build_features(boxes)
    changed = boxes.copy()
    last_day = changed["game_date"].max()
    target_rows = changed["game_date"].eq(last_day)
    changed.loc[target_rows & changed["played"], ["pts", "reb", "ast", "minutes", "fga"]] = 99.0
    after, _ = build_features(changed)
    columns = [*features, "cur_pts", "cur_shape_pts", "ref_pts"]
    pd.testing.assert_frame_equal(base[columns], after[columns])  # o jogo alterado não entra em si mesmo


def test_metodo_atual_reproduz_a_funcao_de_producao():
    boxes = _boxes(games=50, seed=3)
    frame, _ = build_features(boxes)
    played = boxes.loc[boxes["played"]].sort_values(["player_id", "game_date"])
    checked = 0
    for _, row in frame.loc[frame["cur_ok_pts"]].iterrows():
        prior = player_market_prior(played.loc[played["player_id"].eq(row["player_id"])], "pts",
                                    row["season"], row["game_date"])  # fmt: skip
        assert prior is not None
        assert prior["mean"] == pytest.approx(row["cur_pts"])
        assert prior["shape"] == pytest.approx(row["cur_shape_pts"])
        checked += 1
    assert checked > 50


def test_conjunto_de_producao_exclui_variaveis_tardias():
    _, features = build_features(_boxes())
    assert LATE_FEATURES <= set(features)
    assert not LATE_FEATURES & set(production_features(features))


def test_escolha_de_distribuicao_e_ece():
    rng = np.random.default_rng(0)
    mean = rng.uniform(2, 20, 4000)
    counts = rng.poisson(mean)
    assert cal.choose_distribution(mean, counts)["kind"] in {"poisson", "negbin"}
    over = rng.negative_binomial(2, 2 / (2 + mean))
    chosen = cal.choose_distribution(mean, over)
    assert chosen["kind"] == "negbin" and chosen["shape"] <= 3
    assert set(cal.choose_calibrator(np.full(200, 0.5), np.tile([0.0, 1.0], 100))[1]) == {"identity", "platt"}
    p = rng.uniform(0.05, 0.95, 20000)
    y = (rng.uniform(size=p.size) < p).astype(float)
    assert cal.expected_calibration_error(p, y) < 0.02
    assert cal.expected_calibration_error(np.clip(p + 0.2, 0, 1), y) > 0.1


def test_dispersao_por_tamanho_acerta_a_faixa_de_titulares_e_reservas():
    rng = np.random.default_rng(0)
    mean = rng.uniform(3, 30, 8000)
    shape = 0.15 * mean**1.4  # como nos pontos reais: reserva varia mais, em proporção, que titular
    actual = rng.negative_binomial(shape, shape / (shape + mean))

    def outside(params, group):
        """Fração acima do percentil 90 e abaixo do 10, pela própria P(X > linha)."""
        over = cal.over_probability(params, mean[group], actual[group] + 0.5)
        at_least = cal.over_probability(params, mean[group], actual[group] - 0.5)
        return float(np.mean(at_least < 0.1) + np.mean(over > 0.9))

    sized, single = cal.fit_sized_negbin(mean, actual), cal.fit_distribution("negbin", mean, actual)
    assert sized["power"] == pytest.approx(1.4, abs=0.15)
    stars = mean > 25
    assert outside(sized, stars) == pytest.approx(0.2, abs=0.05)
    assert outside(single, stars) < 0.1  # a dispersão única alarga demais a faixa do titular


def _gate_rows(gain: float, folds: int = 5, n: int = 1500, seed: int = 0):
    rng = np.random.default_rng(seed)
    parts, reports = [], []
    for k in range(folds):
        actual = rng.poisson(10, n).astype(float)
        current = actual + rng.normal(0, 4, n)
        candidate = actual + rng.normal(0, 4 * (1 - gain), n)
        over = (actual > 9.5).astype(float)
        p = np.full(n, over.mean())
        # Chance calibrada de quem sabe um pouco mais que a taxa constante.
        hint = np.where(rng.random(n) < 0.7, over, 1 - over)
        informed = pd.Series(over).groupby(hint).transform("mean").to_numpy()
        parts.append(pd.DataFrame({
            "fold": f"F{k}", "market": "pts", "game_id": rng.integers(0, 300, n) + 1000 * k, "actual": actual,
            "pred_selected": candidate, "pred_metodo_atual": current, "over": over,
            "p_selected": informed, "p_metodo_atual": p, "p_constante": p, "player_id": np.arange(n),
            "game_date": pd.Timestamp("2026-12-26") - pd.Timedelta(days=30 * (folds - 1 - k)),
        }))  # fmt: skip
        mae = lambda x, a=actual: float(np.mean(np.abs(x - a)))  # noqa: E731
        reports.append({
            "fold": f"F{k}", "selected": "xgboost", "validation_mae": {},
            "test_period": ["2025-01-01", "2025-02-01"],
            "test": {"xgboost": {"mae": mae(candidate), "n": n},
                     "metodo_atual": {"mae": mae(current), "n": n}},
            "probability": {"metodo_atual": {"constant": {"brier": float(np.mean((p - over) ** 2))}}},
        })  # fmt: skip
    return {"market": "pts", "features": ["pts_mean10"], "folds": reports}, pd.concat(
        parts, ignore_index=True
    )


def test_criterios_de_promocao():
    report, rows = _gate_rows(gain=0.10)
    good = registry.evaluate_market(report, rows, ["pts_mean10"])
    assert good["approved"], good["checks"]
    report, rows = _gate_rows(gain=0.002)
    weak = registry.evaluate_market(report, rows, ["pts_mean10"])
    assert not weak["approved"] and not weak["checks"]["melhora_minima"]
    leak = registry.evaluate_market(*_gate_rows(gain=0.10), ["starter"])
    assert not leak["checks"]["sem_vazamento"]
    report, rows = _gate_rows(gain=0.10, folds=2)
    assert not registry.evaluate_market(report, rows, ["pts_mean10"])["checks"]["janelas"]


def test_relatorio_da_sombra_exige_jogos_e_intervalo():
    def liquidadas(games, served, shadow, n=1200):
        rng = np.random.default_rng(1)
        over = rng.random(n) < 0.7  # a chance verdadeira é 70%
        chances = {"hit_probability": 0.5, "shadow_probability": shadow, "shadow_hit_probability": None}
        return pd.DataFrame(
            {
                "market": "pts",
                "game_key": [f"g{i % games}" for i in range(n)],
                "outcome": np.where(over, "WIN", "LOSS"),
                "odds": 1.9,
                "probability": served,
                "features": json.dumps(chances),
            }
        )

    (better,) = registry.shadow_report(liquidadas(100, served=0.5, shadow=0.7))
    assert better["idea"] == "motor" and better["games"] == 100
    assert better["verdict"] == "melhor" and better["ci95"][1] < 0
    assert registry.shadow_report(liquidadas(100, served=0.7, shadow=0.5))[0]["verdict"] == "pior"
    assert registry.shadow_report(liquidadas(20, served=0.5, shadow=0.7))[0]["verdict"] == "sem_prova"
    antigas = liquidadas(100, 0.5, 0.7).assign(features="{}")  # gravadas antes da sombra
    assert registry.shadow_report(antigas) == [] == registry.shadow_report(antigas.head(0))


def test_promocao_exige_ganhar_da_melhor_referencia():
    report, rows = _gate_rows(gain=0.10)
    good = registry.evaluate_market(report, rows, ["pts_mean10"])
    assert good["against_best"]["ci95"][1] < 0 and good["against_best"]["reserved"]["games"] >= 50
    # Vence o método atual com folga, mas empata com o modelo que já está no ar.
    tie = registry.evaluate_market(report, rows, ["pts_mean10"], production=rows)
    assert tie["against_best"]["reference"] == "producao" and not tie["checks"]["log_loss"]
    # Produção pior, mas sem previsão para parte das linhas: não dá para comparar, não promove.
    older = rows.assign(p_selected=rows["p_constante"])
    assert registry.evaluate_market(report, rows, ["pts_mean10"], production=older)["approved"]
    partial = registry.evaluate_market(report, rows, ["pts_mean10"], production=older.iloc[3000:])
    assert not partial["checks"]["log_loss"] and not partial["approved"]


def test_janela_reservada_e_so_de_jogos_nunca_vistos(tmp_path):
    report, rows = _gate_rows(gain=0.10)
    seen = registry.evaluate_market(report, rows, ["pts_mean10"], seen="2026-12-26")
    assert not seen["checks"]["janela_reservada"] and seen["checks"]["log_loss"] and not seen["approved"]
    # Ganha no conjunto e perde nos jogos novos: reprovado.
    worse = rows.copy()
    fresh = worse["game_date"].eq(pd.Timestamp("2026-12-26"))
    worse.loc[fresh, "p_selected"] = worse.loc[fresh, "p_constante"] - 0.1
    failed = registry.evaluate_market(report, worse, ["pts_mean10"])
    assert failed["checks"]["log_loss"] and not failed["checks"]["janela_reservada"]
    # Cada tentativa registrada gasta os jogos que viu, mesmo reprovada.
    path = tmp_path / "registry.sqlite"
    assert registry.seen_until(path) == registry.SEEN_UNTIL
    payload = _payload(report) | {"data": {"first_day": "2022-10-18", "last_day": "2027-01-10"}}
    registry.register_experiment(path, payload, worse)
    assert registry.seen_until(path) == "2027-01-10"
    again = registry.register_experiment(path, payload, rows)
    assert again["attempt"] == 2 and not again["decisions"]["pts"]["approved"]


def _payload(report):
    return {"data": {"first_day": "2022-10-18", "last_day": "2026-12-01"}, "features": ["pts_mean10"],
            "folds": [], "markets": [report]}  # fmt: skip


def test_registro_append_only_promocao_e_rollback(tmp_path):
    path = tmp_path / "registry.sqlite"
    report, rows = _gate_rows(gain=0.10)
    first = registry.register_experiment(path, _payload(report), rows)
    assert first["decisions"]["pts"]["approved"]
    assert registry.production_model(path, "pts")["id"] == f"pts-{first['id']}"
    blind = registry.register_experiment(path, _payload(report), rows)  # sem as previsões da produção
    assert not blind["decisions"]["pts"]["approved"]
    older = rows.assign(p_selected=rows["p_metodo_atual"])  # o modelo no ar era pior
    second = registry.register_experiment(path, _payload(report), rows, older)
    assert registry.production_model(path, "pts")["id"] == f"pts-{second['id']}"
    status = registry.model_status(path).set_index("model_id")["status"]
    assert status[f"pts-{first['id']}"] == "aposentado"
    assert registry.rollback(path, "pts") == f"pts-{first['id']}"
    assert registry.production_model(path, "pts")["id"] == f"pts-{first['id']}"
    weak_report, weak_rows = _gate_rows(gain=0.0)
    registry.register_experiment(path, _payload(weak_report), weak_rows)
    assert registry.production_model(path, "pts")["id"] == f"pts-{first['id']}"  # reprovado não substitui
    with registry.connect(path) as connection:
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            connection.execute("DELETE FROM experiments")
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            connection.execute("UPDATE model_events SET status='producao'")


def _error_rows(b2b_bias: float, folds: int = 4, n: int = 3000, seed: int = 5) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    parts = []
    for k in range(folds):
        actual = rng.poisson(12, n).astype(float)
        b2b = (rng.uniform(size=n) < 0.2).astype(int)
        pred = actual + rng.normal(0, 3, n) + b2b_bias * b2b
        parts.append(pd.DataFrame({
            "fold": f"F{k}", "market": "pts", "game_id": rng.integers(0, 600, n) + 1000 * k,
            "game_date": pd.Timestamp("2025-01-01") + pd.Timedelta(days=30 * k), "actual": actual,
            "pred_selected": pred, "pred_metodo_atual": actual + rng.normal(0, 3.2, n), "b2b": b2b,
            "home": rng.integers(0, 2, n), "returning": 0, "minutes_trend": 0.0, "minutes_5": 28.0,
            "pos_guard": 0, "pos_center": 0, "opp_allows_pts": 1.0, "expected_pace": rng.normal(100, 2, n),
            "line": actual.mean() + 0.5, "season_games": 30, "margin": rng.normal(0, 10, n),
            "player_name": "J" + pd.Series(rng.integers(0, 50, n)).astype(str), "opponent": "AAA",
        }))  # fmt: skip
    return pd.concat(parts, ignore_index=True)


def test_inteligencia_de_erros_acha_vies_real_e_valida_a_correcao():
    found = errors.analyze(_error_rows(b2b_bias=2.0))
    b2b = [i for i in found["insights"] if i["segment"] == "b2b"]
    assert b2b and b2b[0]["excess_bias"] > 1.0
    assert b2b[0]["correction"]["status"] == "Melhora fora da amostra"
    clean = errors.analyze(_error_rows(b2b_bias=0.0))
    assert not [i for i in clean["insights"] if i["segment"] == "b2b"]


def test_amostra_pequena_e_declarada():
    found = errors.analyze(_error_rows(b2b_bias=2.0, n=200, folds=1))
    statuses = {s["status"] for s in found["segments"]}
    assert "Amostra insuficiente" in statuses
    assert not found["insights"]
