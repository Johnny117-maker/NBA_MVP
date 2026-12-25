"""Registro de experimentos e modelos, com critérios de promoção e rollback. Nada é apagado.

Política avaliada por mercado: a cada retreino, treinar todos os algoritmos e usar o de menor erro na
validação ("seleção por validação"). É essa política, ponta a ponta, que o walk-forward testa. O
ensemble é medido e reportado, mas não promovido: seus pesos são ajustados na própria validação.

Um candidato só vai para produção se, no teste fora da amostra, passar em todos os critérios abaixo.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from . import calibration as cal
from .features import LATE_FEATURES

POLICY = "selecao_por_validacao"
GATES = {
    "min_test_rows": 5000,
    "min_folds": 4,
    "min_improvement": 0.01,  # MAE pelo menos 1% menor que o método atual
    "min_fold_win_share": 0.75,  # melhor em pelo menos 3 de cada 4 janelas
    "max_ece": 0.03,
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS experiments (
    id TEXT PRIMARY KEY, created_at TEXT NOT NULL, data TEXT NOT NULL, features TEXT NOT NULL,
    folds TEXT NOT NULL, summary TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS models (
    id TEXT PRIMARY KEY, experiment_id TEXT NOT NULL REFERENCES experiments(id), created_at TEXT NOT NULL,
    market TEXT NOT NULL, name TEXT NOT NULL, version TEXT NOT NULL, policy TEXT NOT NULL,
    features TEXT NOT NULL, training_period TEXT NOT NULL, validation TEXT NOT NULL, test TEXT NOT NULL,
    gates TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS model_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, model_id TEXT NOT NULL REFERENCES models(id), at TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('candidato','producao','rejeitado','aposentado')),
    reason TEXT NOT NULL
);
"""
_IMMUTABLE = ("experiments", "models", "model_events")


def connect(path: str | Path) -> closing[sqlite3.Connection]:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=15)
    connection.row_factory = sqlite3.Row
    connection.executescript(SCHEMA)
    for table in _IMMUTABLE:
        for action in ("UPDATE", "DELETE"):
            connection.execute(
                f"CREATE TRIGGER IF NOT EXISTS {table}_no_{action.lower()} BEFORE {action} ON {table} "
                "BEGIN SELECT RAISE(ABORT,'Registro de modelos é append-only'); END"
            )
    return closing(connection)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def bootstrap_means(diff: np.ndarray, clusters: np.ndarray, draws: int = 1000, seed: int = 7) -> np.ndarray:
    """Médias reamostrando jogos inteiros (linhas do mesmo jogo são dependentes)."""
    frame = pd.DataFrame({"d": diff, "c": clusters}).groupby("c")["d"].agg(["sum", "count"])
    sums, counts = frame["sum"].to_numpy(), frame["count"].to_numpy()
    picks = np.random.default_rng(seed).integers(0, len(sums), size=(draws, len(sums)))
    return sums[picks].sum(axis=1) / counts[picks].sum(axis=1)


def cluster_bootstrap(diff: np.ndarray, clusters: np.ndarray) -> list[float]:
    """IC 95% da diferença média, por bootstrap de jogos."""
    means = bootstrap_means(diff, clusters)
    return [float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))]


def paired_log_loss(
    candidate: np.ndarray, reference: np.ndarray, outcome: np.ndarray, games: np.ndarray
) -> dict:
    """Log loss do candidato menos o da referência linha a linha, com IC 95% por jogo (negativo: melhor)."""
    diff = cal.row_log_loss(candidate, outcome) - cal.row_log_loss(reference, outcome)
    return {"difference": float(diff.mean()), "ci95": cluster_bootstrap(diff, games)}


# O que roda em sombra: (chance servida, chance alternativa), ambas gravadas em cada previsão.
SHADOWS = {
    "motor": ("probability", "shadow_probability"),
    "mistura_mercado": ("hit_probability", "shadow_hit_probability"),
}
SHADOW_MIN_GAMES = 50  # com menos jogos o intervalo por jogo é estreito demais para confiar


def shadow_report(settled: pd.DataFrame) -> list[dict]:
    """Chances em sombra × servidas nas linhas reais liquidadas (uma por seleção), por mercado e ideia."""
    rows = settled.loc[settled["odds"].gt(1) & settled["outcome"].isin(["WIN", "LOSS"])]
    stored = pd.DataFrame([json.loads(f) for f in rows["features"]], index=rows.index)
    rows = rows[["market", "game_key", "outcome", "probability"]].join(
        stored.reindex(columns=["hit_probability", "shadow_probability", "shadow_hit_probability"])
    )
    out = []
    for name, (served, shadow) in SHADOWS.items():
        for market, data in rows.dropna(subset=[served, shadow]).groupby("market"):
            y, games = data["outcome"].eq("WIN").to_numpy(float), data["game_key"].to_numpy()
            p, q = data[served].to_numpy(float), data[shadow].to_numpy(float)
            result = paired_log_loss(q, p, y, games)
            low, high = result["ci95"]
            enough = data["game_key"].nunique() >= SHADOW_MIN_GAMES
            out.append(
                {
                    "idea": name,
                    "market": market,
                    "n": int(len(data)),
                    "games": int(data["game_key"].nunique()),
                    "log_loss_served": cal.log_loss(p, y),
                    "log_loss_shadow": cal.log_loss(q, y),
                    **result,
                    "verdict": "sem_prova"
                    if not enough or low <= 0 <= high
                    else "melhor"
                    if high < 0
                    else "pior",
                }
            )
    return out


def evaluate_market(report: dict, rows: pd.DataFrame, features: list[str]) -> dict:
    """Aplica os critérios de promoção ao resultado de teste de um mercado."""
    folds = report["folds"]
    y = rows["actual"].to_numpy()
    cand, cur = rows["pred_selected"].to_numpy(), rows["pred_metodo_atual"].to_numpy()
    mae_cand, mae_cur = float(np.mean(np.abs(cand - y))), float(np.mean(np.abs(cur - y)))
    wins = [f["test"][f["selected"]]["mae"] < f["test"]["metodo_atual"]["mae"] for f in folds]
    ci = cluster_bootstrap(np.abs(cand - y) - np.abs(cur - y), rows["game_id"].to_numpy())
    over = rows["over"].to_numpy()
    n_by_fold = {f["fold"]: f["test"]["metodo_atual"]["n"] for f in folds}
    constant = sum(
        f["probability"]["metodo_atual"]["constant"]["brier"] * n_by_fold[f["fold"]] for f in folds
    )
    probability = {
        "brier_candidate": cal.brier(rows["p_selected"].to_numpy(), over),
        "brier_current": cal.brier(rows["p_metodo_atual"].to_numpy(), over),
        "brier_constant": constant / max(1, sum(n_by_fold.values())),
        "ece_candidate": cal.expected_calibration_error(rows["p_selected"].to_numpy(), over),
        "log_loss_candidate": cal.log_loss(rows["p_selected"].to_numpy(), over),
        "log_loss_current": cal.log_loss(rows["p_metodo_atual"].to_numpy(), over),
    }
    improvement = 1 - mae_cand / mae_cur
    checks = {
        "volume": len(rows) >= GATES["min_test_rows"],
        "janelas": len(folds) >= GATES["min_folds"],
        "melhora_minima": improvement >= GATES["min_improvement"],
        "consistencia": np.mean(wins) >= GATES["min_fold_win_share"] if wins else False,
        "intervalo_confianca": ci[1] < 0,
        "calibracao_brier": probability["brier_candidate"]
        <= min(probability["brier_current"], probability["brier_constant"]),
        "calibracao_ece": probability["ece_candidate"] <= GATES["max_ece"],
        "sem_vazamento": not (set(features) & LATE_FEATURES),
    }
    return {
        "test_rows": int(len(rows)),
        "folds": len(folds),
        "mae_candidate": mae_cand,
        "mae_current": mae_cur,
        "improvement": improvement,
        "fold_wins": int(sum(wins)),
        "mae_difference_ci95": ci,
        "probability": probability,
        "selected_by_fold": [f["selected"] for f in folds],
        "checks": {k: bool(v) for k, v in checks.items()},
        "approved": all(checks.values()),
    }


def _events(connection: sqlite3.Connection) -> pd.DataFrame:
    return pd.read_sql_query(
        "SELECT e.*, m.market, m.version, m.created_at AS model_created FROM model_events e "
        "JOIN models m ON m.id = e.model_id ORDER BY e.id",
        connection,
    )


def model_status(path: str | Path) -> pd.DataFrame:
    """Último status de cada modelo."""
    if not Path(path).exists():
        return pd.DataFrame()
    with connect(path) as connection:
        events = _events(connection)
    return events.groupby("model_id").tail(1).reset_index(drop=True)


def production_model(path: str | Path, market: str) -> dict | None:
    status = model_status(path)
    if status.empty:
        return None
    current = status.loc[status["market"].eq(market) & status["status"].eq("producao")]
    if current.empty:
        return None
    with connect(path) as connection:
        row = connection.execute(
            "SELECT * FROM models WHERE id=?", (current.iloc[-1]["model_id"],)
        ).fetchone()
    return {
        k: json.loads(row[k])
        if k in {"features", "training_period", "validation", "test", "gates"}
        else row[k]
        for k in row.keys()
    }


def register_experiment(path: str | Path, payload: dict, predictions: pd.DataFrame) -> dict:
    """Grava o experimento, um modelo candidato por mercado e a decisão de promoção de cada um."""
    created = _now()
    digest = hashlib.sha256(
        json.dumps([payload["data"], payload["features"], uuid.uuid4().hex]).encode()
    ).hexdigest()
    experiment_id = digest[:16]
    decisions = {}
    with connect(path) as connection, connection:
        connection.execute(
            "INSERT INTO experiments VALUES (?,?,?,?,?,?)",
            (
                experiment_id,
                created,
                json.dumps(payload["data"]),
                json.dumps(payload["features"]),
                json.dumps(payload["folds"]),
                json.dumps({"markets": [r["market"] for r in payload["markets"]]}),
            ),
        )
        for report in payload["markets"]:
            market = report["market"]
            rows = predictions.loc[predictions["market"].eq(market)]
            if rows.empty or not report["folds"]:
                continue
            gates = evaluate_market(report, rows, payload["features"])
            model_id = f"{market}-{experiment_id}"
            last = report["folds"][-1]
            connection.execute(
                "INSERT INTO models VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    model_id,
                    experiment_id,
                    created,
                    market,
                    f"{market}-{POLICY}",
                    f"{market}-{experiment_id[:8]}",
                    POLICY,
                    json.dumps(report["features"]),
                    json.dumps({"first": payload["data"]["first_day"], "last": payload["data"]["last_day"]}),
                    json.dumps({f["fold"]: f["validation_mae"] for f in report["folds"]}),
                    json.dumps(
                        {f["fold"]: f["test"] for f in report["folds"]}
                        | {"ultima_janela": last["test_period"]}
                    ),
                    json.dumps(gates, default=float),
                ),
            )
            connection.execute(
                "INSERT INTO model_events (model_id, at, status, reason) VALUES (?,?,?,?)",
                (model_id, created, "candidato", "Experimento walk-forward registrado"),
            )
            if gates["approved"]:
                _promote(connection, market, model_id, created, "Aprovado em todos os critérios de promoção")
            else:
                failed = [k for k, ok in gates["checks"].items() if not ok]
                connection.execute(
                    "INSERT INTO model_events (model_id, at, status, reason) VALUES (?,?,?,?)",
                    (model_id, created, "rejeitado", "Reprovado em: " + ", ".join(failed)),
                )
            decisions[market] = {
                "approved": gates["approved"],
                "improvement": round(gates["improvement"], 4),
                "checks": gates["checks"],
            }
    return {"id": experiment_id, "decisions": decisions}


def _promote(connection: sqlite3.Connection, market: str, model_id: str, at: str, reason: str) -> None:
    events = _events(connection)
    latest = events.groupby("model_id").tail(1)
    for previous in latest.loc[latest["market"].eq(market) & latest["status"].eq("producao"), "model_id"]:
        connection.execute(
            "INSERT INTO model_events (model_id, at, status, reason) VALUES (?,?,?,?)",
            (previous, at, "aposentado", f"Substituído por {model_id}"),
        )
    connection.execute(
        "INSERT INTO model_events (model_id, at, status, reason) VALUES (?,?,?,?)",
        (model_id, at, "producao", reason),
    )


def rollback(path: str | Path, market: str) -> str | None:
    """Volta ao modelo que estava em produção antes do atual. Devolve o id reativado (ou None)."""
    with connect(path) as connection, connection:
        events = _events(connection)
        produced = events.loc[events["market"].eq(market) & events["status"].eq("producao")]
        latest = events.groupby("model_id").tail(1).set_index("model_id")["status"]
        current = [m for m in produced["model_id"] if latest.get(m) == "producao"]
        earlier = [m for m in dict.fromkeys(produced["model_id"][::-1]) if m not in current]
        if not earlier:
            return None
        _promote(connection, market, earlier[0], _now(), "Rollback manual")
        return earlier[0]
