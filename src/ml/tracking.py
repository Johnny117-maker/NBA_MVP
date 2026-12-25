"""Memória permanente das previsões da plataforma e de seus resultados.

Regras:
- Uma previsão nunca é alterada nem apagada (gatilhos no SQLite). Se a odd, a linha, a probabilidade
  ou a versão do modelo mudam, nasce um registro novo; o anterior continua mostrando o que o modelo
  sabia naquele instante.
- O resultado fica em outra tabela, também imutável, gravado uma única vez por previsão.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from collections.abc import Collection, Iterable, Mapping
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from ..betting.tracker import index_by_day, resolve
from ..deploy_mode import read_only_active

SCHEMA = """
CREATE TABLE IF NOT EXISTS predictions (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    game_key TEXT NOT NULL,
    game_date TEXT NOT NULL,
    tipoff TEXT,
    bet_type TEXT NOT NULL,
    subject TEXT NOT NULL,
    player_id INTEGER,
    team TEXT,
    opponent TEXT,
    market TEXT NOT NULL,
    statistic TEXT NOT NULL,
    side TEXT NOT NULL,
    line REAL,
    line_source TEXT NOT NULL,
    odds REAL,
    bookmaker TEXT,
    probability REAL NOT NULL,
    raw_probability REAL,
    projection REAL,
    expected_value REAL,
    edge REAL,
    grade TEXT,
    confidence TEXT,
    model TEXT NOT NULL,
    model_version TEXT NOT NULL,
    features TEXT NOT NULL,
    data_source TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_predictions_day ON predictions(game_date);
CREATE INDEX IF NOT EXISTS idx_predictions_market ON predictions(market);
CREATE TRIGGER IF NOT EXISTS predictions_no_update BEFORE UPDATE ON predictions
 BEGIN SELECT RAISE(ABORT,'Previsões são imutáveis'); END;
CREATE TRIGGER IF NOT EXISTS predictions_no_delete BEFORE DELETE ON predictions
 BEGIN SELECT RAISE(ABORT,'Previsões são imutáveis'); END;
CREATE TABLE IF NOT EXISTS prediction_results (
    prediction_id TEXT PRIMARY KEY REFERENCES predictions(id),
    actual REAL,
    line REAL,
    outcome TEXT NOT NULL CHECK (outcome IN ('WIN','LOSS','PUSH','VOID')),
    abs_error REAL,
    pct_error REAL,
    processed_at TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS results_no_update BEFORE UPDATE ON prediction_results
 BEGIN SELECT RAISE(ABORT,'Resultados são imutáveis'); END;
CREATE TRIGGER IF NOT EXISTS results_no_delete BEFORE DELETE ON prediction_results
 BEGIN SELECT RAISE(ABORT,'Resultados são imutáveis'); END;
"""

_OUTCOME = {"ganha": "WIN", "perdida": "LOSS", "devolvida": "PUSH", "anulada": "VOID"}
# fair_probability: preço da casa sem margem, para medir o modelo contra o mercado (audit/01).
_FEATURE_KEYS = (
    "expected_minutes",
    "injury_status",
    "rest_days",
    "low",
    "high",
    "push_probability",
    "fair_probability",
    "hit_probability",
    "shadow_probability",
    "shadow_hit_probability",
    "top_pick",
)
_PROFILE_KEYS = ("season_games", "season_mean", "last5", "last10", "std", "minutes_last10", "usage_last10")


def predictions_path(tracker_path: str | Path | None = None) -> Path:
    """Ao lado do Bet Tracker (NBA_TRACKER_PATH ou data/bet_tracker.sqlite)."""
    if tracker_path is None:
        from ..app_paths import data_path

        tracker_path = os.environ.get("NBA_TRACKER_PATH") or data_path("bet_tracker.sqlite")
    return Path(tracker_path).with_name("predictions.sqlite")


def database_predictions_path(db_path: str | Path) -> Path:
    """Ao lado do banco recebido (nunca o arquivo real quando o banco é de teste)."""
    return predictions_path(
        os.environ.get("NBA_TRACKER_PATH") or Path(db_path).with_name("bet_tracker.sqlite")
    )


def settle_from_database(db_path: str | Path, today: str, path: str | Path | None = None) -> int:
    """Liquida a memória usando o histórico do banco principal (usado pela atualização diária)."""
    from ..betting.service import load_context
    from ..live_store import called_off_games

    path = Path(path) if path else database_predictions_path(db_path)
    if not path.exists():
        return 0
    context = load_context(db_path)
    if context["history"].empty:
        return 0
    return settle_predictions(
        path,
        context["history"],
        context["team_table"],
        today,
        context["player_aliases"],
        called_off_games(db_path, today),
    )


def connect(path: str | Path) -> closing[sqlite3.Connection]:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=15)
    connection.row_factory = sqlite3.Row
    if not read_only_active():
        # Sem WAL, quem lê o arquivo (dezenas de MB) impede a gravação: em 25/12/2026 uma se perdeu assim.
        connection.execute("PRAGMA journal_mode=WAL")
    connection.executescript(SCHEMA)
    return closing(connection)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def prediction_id(card: dict, model_version: str) -> str:
    """Muda quando muda qualquer coisa que o modelo ou o mercado sabiam."""
    key = json.dumps(
        [
            card["id"],
            card.get("odds"),
            card.get("bookmaker"),
            round(float(card["probability"]), 4),
            model_version,
        ]
    )
    return hashlib.sha256(key.encode()).hexdigest()[:24]


def _model(card: dict, versions: dict[str, str]) -> tuple[str, str]:
    model = card.get("model") or {}
    if model.get("source") == "ml":
        return f"ml-{card['market']}-{model['selected']}", model["version"]
    if card["bet_type"] == "player":
        return "props-media-encolhida-binomial-negativa", versions.get("player", "sem-calibracao")
    return "times-elo-ridge", versions.get("game", "desconhecida")


def record_predictions(path: str | Path, cards: Iterable[dict], day: str, versions: dict[str, str]) -> int:
    """Grava as previsões ainda não registradas. Devolve quantas são novas."""
    rows = []
    created = _now()
    for card in cards:
        model, version = _model(card, versions)
        profile = card.get("profile") or {}
        features = {k: card.get(k) for k in _FEATURE_KEYS} | {k: profile.get(k) for k in _PROFILE_KEYS}
        features |= {"calibrated": card.get("calibrated"), "risks": card.get("risks", [])}
        rows.append(
            (
                prediction_id(card, version),
                created,
                card["game_key"],
                day,
                card.get("tipoff"),
                card["bet_type"],
                card["selection"],
                card.get("player_id"),
                card.get("team"),
                card.get("opponent"),
                card["market"],
                card["market_label"],
                card["side"],
                card.get("line"),
                card.get("line_source") or "",
                card.get("odds"),
                card.get("bookmaker"),
                float(card["probability"]),
                card.get("raw_probability"),
                card.get("projection"),
                card.get("expected_value"),
                card.get("edge"),
                card.get("grade"),
                card.get("confidence"),
                model,
                version,
                json.dumps(features, default=str),
                "The Odds API" if card.get("odds") else "Linha de referência da plataforma",
            )
        )
    if not rows:
        return 0
    with connect(path) as connection, connection:
        before = connection.total_changes
        connection.executemany(
            f"INSERT OR IGNORE INTO predictions VALUES ({','.join('?' * len(rows[0]))})", rows
        )
        return connection.total_changes - before


def settle_predictions(
    path: str | Path,
    player_history: pd.DataFrame,
    team_games: pd.DataFrame,
    today: str,
    aliases: Mapping[int, int] | None = None,
    called_off: Collection[str] = (),
) -> int:
    """Grava o resultado das previsões de dias encerrados que já têm box score."""
    with connect(path) as connection, connection:
        pending = connection.execute(
            "SELECT p.* FROM predictions p LEFT JOIN prediction_results r ON r.prediction_id = p.id "
            "WHERE r.prediction_id IS NULL AND p.game_date < ?",
            (today,),
        ).fetchall()
        if not pending:
            return 0
        results = []
        players, teams = index_by_day(player_history, "player_id"), index_by_day(team_games, "team")
        for row in pending:
            bet = dict(row)
            result = resolve(bet, players, teams, aliases, called_off)
            if result is None:
                continue  # box score ainda não chegou
            status, actual = result
            projection = bet["projection"]
            abs_error = abs(actual - projection) if actual is not None and projection is not None else None
            pct_error = abs_error / abs(actual) if abs_error is not None and actual else None
            results.append((bet["id"], actual, bet["line"], _OUTCOME[status], abs_error, pct_error, _now()))
        # Grava tudo de uma vez no fim: conferir milhares de previsões não segura o banco para as novas.
        # OR IGNORE: dois pedidos simultâneos não falham nem gravam o resultado duas vezes.
        before = connection.total_changes
        connection.executemany("INSERT OR IGNORE INTO prediction_results VALUES (?,?,?,?,?,?,?)", results)
        return connection.total_changes - before


def load_predictions(path: str | Path) -> pd.DataFrame:
    """Previsões com resultado (quando houver). Status: pendente ou liquidada."""
    if not Path(path).exists():
        return pd.DataFrame()
    with connect(path) as connection:
        frame = pd.read_sql_query(
            "SELECT p.*, r.actual, r.outcome, r.abs_error, r.pct_error, r.processed_at "
            "FROM predictions p LEFT JOIN prediction_results r ON r.prediction_id = p.id",
            connection,
        )
    frame["status"] = frame["outcome"].map(lambda o: "pendente" if o is None or pd.isna(o) else "liquidada")
    return frame


def latest_selections(frame: pd.DataFrame) -> pd.DataFrame:
    """Uma previsão por seleção (jogo, jogador, mercado, linha): cada atualização de odds grava uma
    linha nova, e os dois lados da linha são gravados. Vale a última e, nela, o lado favorecido."""
    return (
        frame.sort_values(["created_at", "probability"])
        .groupby(["game_key", "player_id", "market", "line"], dropna=False)
        .tail(1)
    )
