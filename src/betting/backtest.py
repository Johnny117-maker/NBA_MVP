"""Backtest das probabilidades de props, sem vazamento.

Para cada jogador-partida da janela, a projeção usa só os jogos anteriores
(`player_market_prior` com corte na data), a linha é a referência da plataforma
(média da temporada arredondada + 0,5) e o evento é "passou da linha".

ROI histórico não é calculado aqui: exigiria odds históricas, que o projeto não tem.
O ROI real vem do Bet Tracker.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .markets import player_market_prior, side_probabilities

BACKTEST_MARKETS = ("pts", "reb", "ast", "pra")


def probability_backtest(
    history: pd.DataFrame, days: int = 14, markets: tuple[str, ...] = BACKTEST_MARKETS
) -> pd.DataFrame:
    if history.empty:
        return pd.DataFrame()
    end = history["game_date"].max()
    start = end - pd.Timedelta(days=days - 1)
    records = []
    for _, rows in history.groupby("player_id", sort=False):
        rows = rows.sort_values("game_date")
        targets = rows.loc[rows["game_date"].ge(start)]
        for target in targets.itertuples(index=False):
            for market in markets:
                prior = player_market_prior(rows, market, target.season, target.game_date)
                if prior is None or prior["minutes"] < 15 or prior["season_games"] < 3:
                    continue
                line = math.floor(prior["reference_mean"]) + 0.5
                over = side_probabilities(prior["mean"], prior["shape"], line)["over"]
                records.append(
                    {
                        "market": market,
                        "game_date": target.game_date,
                        "probability": over,
                        "outcome": float(getattr(target, market) > line),
                        "season_games": prior["season_games"],
                    }
                )
    return pd.DataFrame(records)


def calibration_report(results: pd.DataFrame, bins: int = 10) -> dict:
    """Brier, log loss, referência ingênua e curva de calibração, total e por mercado."""
    if results.empty:
        return {"available": False}

    def score(rows: pd.DataFrame) -> dict:
        p = rows["probability"].clip(1e-6, 1 - 1e-6).to_numpy()
        y = rows["outcome"].to_numpy()
        base_rate = float(y.mean())
        edges = np.linspace(0, 1, bins + 1)
        bucket = np.clip(np.digitize(p, edges) - 1, 0, bins - 1)
        curve = [
            {
                "bin_low": float(edges[b]),
                "bin_high": float(edges[b + 1]),
                "predicted": float(p[bucket == b].mean()),
                "observed": float(y[bucket == b].mean()),
                "n": int((bucket == b).sum()),
            }
            for b in range(bins)
            if (bucket == b).sum() >= 10
        ]
        return {
            "n": int(len(rows)),
            "brier": float(np.mean((p - y) ** 2)),
            # Referência: prever sempre a taxa observada (sem modelo).
            "brier_reference": float(np.mean((base_rate - y) ** 2)),
            "log_loss": float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p))),
            "over_rate": base_rate,
            "mean_probability": float(p.mean()),
            "calibration": curve,
        }

    return {
        "available": True,
        "start": results["game_date"].min().date().isoformat(),
        "end": results["game_date"].max().date().isoformat(),
        "overall": score(results),
        "by_market": {market: score(rows) for market, rows in results.groupby("market")},
        "method": (
            "Cada previsão usa só jogos anteriores à partida. Linha = média da temporada "
            "arredondada + 0,5 (referência da plataforma, não linha de casa)."
        ),
    }


MIN_CALIBRATION_ROWS = 500


def fit_calibration(results: pd.DataFrame) -> dict | None:
    """Calibração de Platt global: logit(p_cal) = a + b × logit(p_bruta).

    Ajustada só com previsões anteriores ao dia em que será usada. Por mercado ficou
    ruidosa demais (inclinação de pontos negativa em 2026-11), então é uma só.
    """
    from sklearn.linear_model import LogisticRegression

    if len(results) < MIN_CALIBRATION_ROWS:
        return None
    x = _logit(results["probability"].to_numpy())[:, None]
    model = LogisticRegression(C=1e6).fit(x, results["outcome"].to_numpy())
    return {
        "intercept": float(model.intercept_[0]),
        "slope": float(model.coef_[0][0]),
        "n": int(len(results)),
        "start": results["game_date"].min().date().isoformat(),
        "end": results["game_date"].max().date().isoformat(),
    }


def _logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(np.asarray(p, dtype=float), 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


def calibrate_over(probability: float, calibration: dict | None) -> float:
    """P(over) calibrada; sem calibração ajustada, devolve a bruta."""
    if calibration is None:
        return probability
    z = calibration["intercept"] + calibration["slope"] * float(_logit(np.array([probability]))[0])
    return float(1 / (1 + math.exp(-z)))
