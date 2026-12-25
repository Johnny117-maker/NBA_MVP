"""Validação walk-forward: treino só com o passado, seleção na validação, avaliação no teste.

Cada janela de teste usa um modelo congelado, treinado com tudo o que veio antes da validação.
A validação (as linhas imediatamente anteriores ao teste) escolhe o modelo, a distribuição, o
calibrador e os pesos do ensemble. O teste só é olhado depois, uma vez.

As probabilidades são avaliadas contra a linha de referência da plataforma (média da temporada
arredondada + 0,5), porque não há linhas de casas históricas.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import calibration as cal
from .models import BENCHMARKS, LEARNERS, ensemble_weights, feature_columns, fit_predict

logger = logging.getLogger(__name__)

MARKETS = ("pts", "reb", "ast", "pra", "fg3m", "stl", "blk", "tov")
VALIDATION_ROWS = 8000
CONTEXT = (
    "b2b",
    "home",
    "returning",
    "missed_games",
    "minutes_trend",
    "team_missing_minutes",
    "expected_pace",
    "strength_diff",
    "season_games",
    "minutes_5",
    "starter",
    "pos_guard",
    "pos_center",
    "playoffs",
)


@dataclass(frozen=True)
class Fold:
    name: str
    start: pd.Timestamp
    end: pd.Timestamp  # exclusivo


def default_folds(last_day: pd.Timestamp) -> list[Fold]:
    """Janelas de ~2 meses nas temporadas 2024-25 e 2025-26, mais a temporada atual até a véspera."""
    folds = []
    for season in (2025, 2026):
        y = season - 1
        bounds = [f"{y}-10-01", f"{y}-12-01", f"{season}-02-01", f"{season}-04-01", f"{season}-07-01"]
        for i in range(4):
            folds.append(
                Fold(f"{y}-{str(season)[2:]} J{i + 1}", pd.Timestamp(bounds[i]), pd.Timestamp(bounds[i + 1]))
            )
    folds.append(Fold("2026-27 J1", pd.Timestamp("2026-10-01"), last_day + pd.Timedelta(days=1)))
    return folds


def _constant(params: dict) -> Callable[[pd.DataFrame], dict]:
    return lambda _data: params


def _period(frame: pd.DataFrame) -> list[str]:
    return [frame["game_date"].min().date().isoformat(), frame["game_date"].max().date().isoformat()]


def _metrics(pred: np.ndarray, actual: np.ndarray) -> dict:
    error = pred - actual
    return {
        "n": int(len(actual)),
        "mae": float(np.mean(np.abs(error))),
        "rmse": float(np.sqrt(np.mean(error**2))),
        "bias": float(np.mean(error)),
    }


def _probability(params_for: Callable[[pd.DataFrame], dict], mean_val, mean_test, val, test, stat) -> dict:
    line_val, line_test = np.floor(val[f"ref_{stat}"]) + 0.5, np.floor(test[f"ref_{stat}"]) + 0.5
    y_val = (val[stat].to_numpy() > line_val).astype(float)
    y_test = (test[stat].to_numpy() > line_test).astype(float)
    p_val = cal.over_probability(params_for(val), mean_val, line_val.to_numpy())
    p_test = cal.over_probability(params_for(test), mean_test, line_test.to_numpy())
    calibrator, scores = cal.choose_calibrator(p_val, y_val)
    p_cal = calibrator.predict(p_test)
    base_rate = float(y_val.mean())
    return {
        "calibrator": calibrator.method,
        "calibrator_scores": scores,
        "raw": {
            "brier": cal.brier(p_test, y_test),
            "log_loss": cal.log_loss(p_test, y_test),
            "ece": cal.expected_calibration_error(p_test, y_test),
        },
        "calibrated": {
            "brier": cal.brier(p_cal, y_test),
            "log_loss": cal.log_loss(p_cal, y_test),
            "ece": cal.expected_calibration_error(p_cal, y_test),
        },
        "constant": {
            "brier": cal.brier(np.full(len(y_test), base_rate), y_test),
            "log_loss": cal.log_loss(np.full(len(y_test), base_rate), y_test),
        },
        "accuracy": float(np.mean((p_cal > 0.5) == y_test)),
        "reliability": cal.reliability(p_cal, y_test),
        "base_rate": base_rate,
        "p_test": p_cal,
        "y_test": y_test,
        "line_test": line_test.to_numpy(),
    }


def run_market(
    frame: pd.DataFrame,
    features: list[str],
    stat: str,
    folds: list[Fold],
    learners: tuple[str, ...] = tuple(LEARNERS),
    progress: Callable[[str], None] | None = None,
) -> tuple[dict, pd.DataFrame]:
    """Avalia todos os candidatos num mercado. Devolve o relatório e as previsões de teste linha a linha."""
    columns = feature_columns(features, stat)
    rows = frame.loc[frame[f"cur_ok_{stat}"].astype(bool) & frame[stat].notna()].sort_values("game_date")
    report: dict = {"market": stat, "features": columns, "folds": []}
    collected = []
    for fold in folds:
        before = rows.loc[rows["game_date"] < fold.start]
        test = rows.loc[(rows["game_date"] >= fold.start) & (rows["game_date"] < fold.end)]
        if len(before) < VALIDATION_ROWS * 3 or test.empty:
            continue
        val, train = before.tail(VALIDATION_ROWS), before.iloc[:-VALIDATION_ROWS]
        started = time.time()
        preds_val = {name: fn(val, stat).to_numpy(float) for name, fn in BENCHMARKS.items()}
        preds_test = {name: fn(test, stat).to_numpy(float) for name, fn in BENCHMARKS.items()}
        for name in learners:
            preds_val[name], preds_test[name] = fit_predict(name, train, [val, test], columns, stat)
        for preds, data in ((preds_val, val), (preds_test, test)):
            for name, value in preds.items():  # referência sem histórico suficiente: usa o método atual
                preds[name] = np.where(np.isfinite(value), value, data[f"cur_{stat}"].to_numpy())
        y_val, y_test = val[stat].to_numpy(float), test[stat].to_numpy(float)
        val_mae = {name: float(np.mean(np.abs(p - y_val))) for name, p in preds_val.items()}
        selected = min(learners, key=lambda name: val_mae[name]) if learners else "metodo_atual"
        members = ["metodo_atual", *learners]
        weights = ensemble_weights(np.column_stack([preds_val[m] for m in members]), y_val)
        preds_val["ensemble"] = np.column_stack([preds_val[m] for m in members]) @ weights
        preds_test["ensemble"] = np.column_stack([preds_test[m] for m in members]) @ weights

        def current_params(data: pd.DataFrame) -> dict:
            return {"kind": "negbin", "player_shape": data[f"cur_shape_{stat}"].to_numpy()}

        probability = {
            "metodo_atual": _probability(
                current_params, preds_val["metodo_atual"], preds_test["metodo_atual"], val, test, stat
            )
        }
        for name in dict.fromkeys([selected, "ensemble"]):
            dist = cal.choose_distribution(preds_val[name], y_val)
            probability[name] = _probability(
                _constant(dist), preds_val[name], preds_test[name], val, test, stat
            )
            probability[name]["distribution"] = {k: v for k, v in dist.items() if k != "scores"}
            probability[name]["distribution_scores"] = dist["scores"]
        fold_report = {
            "fold": fold.name,
            "train_rows": int(len(train)),
            "train_period": _period(train),
            "validation_period": _period(val),
            "test_period": _period(test),
            "validation_mae": val_mae | {"ensemble": float(np.mean(np.abs(preds_val["ensemble"] - y_val)))},
            "test": {name: _metrics(p, y_test) for name, p in preds_test.items()},
            "selected": selected,
            "ensemble_weights": dict(zip(members, map(float, weights), strict=True)),
            "probability": {
                k: {kk: vv for kk, vv in v.items() if kk not in {"p_test", "y_test", "line_test"}}
                for k, v in probability.items()
            },
            "seconds": round(time.time() - started, 1),
        }
        report["folds"].append(fold_report)
        extra = [f"opp_allows_{stat}"] if f"opp_allows_{stat}" in test else []
        base = [
            "game_id",
            "game_date",
            "player_id",
            "player_name",
            "team",
            "opponent",
            "season",
            "minutes",
            "margin",
        ]
        out = test[[*base, *CONTEXT, *extra]].copy()
        out["fold"], out["market"], out["actual"] = fold.name, stat, y_test
        out["line"] = probability["metodo_atual"]["line_test"]
        out["over"] = probability["metodo_atual"]["y_test"]
        for name, p in preds_test.items():
            out[f"pred_{name}"] = p
        out["selected"] = selected
        out["pred_selected"] = preds_test[selected]
        out["p_constante"] = probability["metodo_atual"]["base_rate"]
        for name, item in probability.items():
            out[f"p_{'selected' if name == selected else name}"] = item["p_test"]
        collected.append(out)
        if progress:
            progress(
                f"{stat} {fold.name}: {len(test)} linhas, {fold_report['seconds']}s, escolhido {selected}"
            )
    return report, pd.concat(collected, ignore_index=True) if collected else pd.DataFrame()
