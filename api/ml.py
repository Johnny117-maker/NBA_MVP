"""Rotas do motor de aprendizado: Model Performance Center e Prediction Error Intelligence."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from fastapi import APIRouter

from src.ml import calibration as cal
from src.ml import errors, ml_dir, registry, tracking

from .schemas import clean

router = APIRouter(prefix="/api/ml")
_cache: dict[str, tuple[tuple, Any]] = {}


def _mtime(path: Path) -> int:
    return path.stat().st_mtime_ns if path.exists() else 0


def _cached(name: str, key: tuple, build):
    cached = _cache.get(name)
    if cached is None or cached[0] != key:
        cached = (key, build())
        _cache[name] = cached
    return cached[1]


def _rows() -> pd.DataFrame:
    path = ml_dir() / "test_predictions.parquet"
    return pd.read_parquet(path) if path.exists() else pd.DataFrame()


def _market_summary(report: dict, rows: pd.DataFrame) -> dict:
    folds = report["folds"]
    models = list(folds[0]["test"]) if folds else []
    pooled = {}
    for name in models:
        n = sum(f["test"][name]["n"] for f in folds)
        pooled[name] = {
            "n": n,
            "mae": sum(f["test"][name]["mae"] * f["test"][name]["n"] for f in folds) / n,
            "rmse": float(
                np.sqrt(sum(f["test"][name]["rmse"] ** 2 * f["test"][name]["n"] for f in folds) / n)
            ),
            "bias": sum(f["test"][name]["bias"] * f["test"][name]["n"] for f in folds) / n,
        }
    data = rows.loc[rows["market"].eq(report["market"])] if not rows.empty else rows
    extra: dict = {}
    if not data.empty:
        y = data["over"].to_numpy()
        extra["reliability"] = {
            name: cal.reliability(data[f"p_{name}"].to_numpy(), y)
            for name in ("selected", "metodo_atual", "ensemble")
            if f"p_{name}" in data
        }
        residual_c = (data["pred_selected"] - data["actual"]).to_numpy()
        residual_a = (data["pred_metodo_atual"] - data["actual"]).to_numpy()
        edges = np.linspace(-15, 15, 31) if report["market"] in {"pts", "pra"} else np.linspace(-6, 6, 25)
        extra["error_distribution"] = [
            {"bin": float((lo + hi) / 2), "candidate": int(c), "current": int(a)}
            for lo, hi, c, a in zip(
                edges[:-1],
                edges[1:],
                np.histogram(residual_c, edges)[0],
                np.histogram(residual_a, edges)[0],
                strict=True,
            )
        ]
        sample = data.sample(min(400, len(data)), random_state=1)
        extra["scatter"] = [
            {"predicted": float(p), "actual": float(a)}
            for p, a in zip(sample["pred_selected"], sample["actual"], strict=True)
        ]
    return {
        "market": report["market"],
        "folds": [
            {
                k: f[k]
                for k in (
                    "fold",
                    "train_rows",
                    "train_period",
                    "validation_period",
                    "test_period",
                    "selected",
                    "ensemble_weights",
                    "test",
                    "validation_mae",
                )
            }
            | {
                "probability": {
                    name: {k: v for k, v in item.items() if k != "reliability"}
                    for name, item in f["probability"].items()
                }
            }
            for f in folds
        ],
        "pooled": pooled,
        **extra,
    }


def _performance() -> dict:
    report_path = ml_dir() / "report.json"
    if not report_path.exists():
        return {"available": False, "reason": "Nenhum experimento rodado. Execute scripts/ml_train.py."}
    report = json.loads(report_path.read_text(encoding="utf-8"))
    rows = _rows()
    status = registry.model_status(ml_dir() / "registry.sqlite")
    models = []
    if not status.empty:
        with registry.connect(ml_dir() / "registry.sqlite") as connection:
            gates = {
                r["id"]: json.loads(r["gates"])
                for r in connection.execute("SELECT id, gates FROM models").fetchall()
            }
        for row in status.sort_values("id", ascending=False).to_dict("records"):
            models.append(row | {"gates": gates.get(row["model_id"])})
    return {
        "available": True,
        "created_at": report["created_at"],
        "data": report["data"],
        "features": report["features"],
        "folds": report["folds"],
        "markets": [_market_summary(m, rows) for m in report["markets"] if m["folds"]],
        "models": models,
        "timeline": errors._timeline(rows, "pred_selected") if not rows.empty else [],
    }


ALERT_DAYS, ALERT_MIN = 21, 150


def _alert(priced: pd.DataFrame) -> dict:
    """Alarme de piora: nos últimos 21 dias, o modelo erra mais que a casa além do que a sorte explica
    (diferença pareada de Brier > 2 erros-padrão, com 150+ linhas cotadas). Só avisa: não bloqueia picks."""
    dates = pd.to_datetime(priced["game_date"], errors="coerce")
    recent = priced.loc[dates >= dates.max() - pd.Timedelta(days=ALERT_DAYS)]
    y = recent["outcome"].eq("WIN").to_numpy(float)
    gap = (recent["probability"].to_numpy(float) - y) ** 2 - (1 / recent["odds"].to_numpy(float) - y) ** 2
    if len(gap) < ALERT_MIN:
        return {"alert": False, "alert_gap": None, "alert_n": int(len(gap))}
    mean, se = float(gap.mean()), float(gap.std(ddof=1) / np.sqrt(len(gap)))
    return {"alert": mean - 2 * se > 0, "alert_gap": mean, "alert_n": int(len(gap))}


def _prospective() -> dict:
    """Desempenho real das previsões registradas antes dos jogos (memória de previsões)."""
    frame = tracking.load_predictions(tracking.predictions_path())
    if frame.empty:
        return {"recorded": 0, "settled": 0, "markets": []}
    # Uma previsão por seleção (jogo, jogador, mercado, linha): cada atualização de odds grava uma
    # linha nova, e os dois lados da linha são gravados. Vale a última e, nela, o lado favorecido.
    latest = (
        frame.sort_values(["created_at", "probability"])
        .groupby(["game_key", "player_id", "market", "line"], dropna=False)
        .tail(1)
    )
    settled = latest.loc[latest["status"].eq("liquidada")]
    engine = np.where(settled["model"].astype(str).str.startswith("ml-"), "ml", "metodo_atual")
    markets = []
    for (market, source), data in settled.groupby(["market", engine]):
        decided = data.loc[data["outcome"].isin(["WIN", "LOSS"])]
        y = decided["outcome"].eq("WIN").to_numpy(float)
        priced = decided.loc[decided["odds"].gt(1)]  # odd ausente ou inválida não entra
        y_priced = priced["outcome"].eq("WIN").to_numpy(float)
        profit = np.where(priced["outcome"].eq("WIN"), priced["odds"] - 1, -1.0)
        markets.append(
            {
                "market": market,
                "source": source,  # motor aprendido × método atual: cada um contra a casa
                "settled": int(len(data)),
                "decided": int(len(decided)),
                "mae": float(data["abs_error"].mean()) if data["abs_error"].notna().any() else None,
                "hit_rate": float(y.mean()) if len(y) else None,
                "mean_probability": float(decided["probability"].mean()) if len(y) else None,
                "brier": cal.brier(decided["probability"].to_numpy(), y) if len(y) else None,
                "priced": int(len(priced)),
                "roi_flat": float(profit.mean()) if len(priced) else None,
                # Mesmas linhas cotadas: modelo × casa (1/odd, ainda com a margem, que só a prejudica).
                "brier_priced": cal.brier(priced["probability"].to_numpy(), y_priced)
                if len(priced)
                else None,
                "brier_book": cal.brier(1 / priced["odds"].to_numpy(float), y_priced)
                if len(priced)
                else None,
                **_alert(priced),
            }
        )
    return {
        "recorded": int(len(frame)),
        "selections": int(len(latest)),
        "settled": int(len(settled)),
        "first_day": frame["game_date"].min(),
        "last_day": frame["game_date"].max(),
        "markets": markets,
        "note": "ROI de 1 unidade por previsão cotada. Com poucas centenas de resultados, "
        "é dominado pela sorte. Modelo aprendido e método atual cobrem seleções diferentes (o método "
        "atual fica com linhas inteiras, jogadores sem ligação e mercados sem modelo aprovado): "
        "compare cada um com a casa, não um com o outro.",
    }


@router.get("/performance")
def performance() -> dict:
    key = (_mtime(ml_dir() / "report.json"), _mtime(ml_dir() / "registry.sqlite"))
    result = _cached("performance", key, _performance)
    return clean(result | {"prospective": _prospective()})


@router.get("/errors")
def error_intelligence() -> dict:
    path = ml_dir() / "test_predictions.parquet"
    if not path.exists():
        return {"available": False, "reason": "Nenhum experimento rodado. Execute scripts/ml_train.py."}
    result = _cached("errors", (_mtime(path),), lambda: errors.analyze(_rows()))
    return clean(
        {
            "available": True,
            "thresholds": {
                "min_rows": errors.MIN_ROWS,
                "min_games": errors.MIN_GAMES,
                "min_effect": errors.MIN_EFFECT,
                "alpha": errors.ALPHA,
            },
        }
        | result
    )
