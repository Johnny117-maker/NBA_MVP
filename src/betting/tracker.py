"""Bet Tracker: registro de palpites, liquidação pelo box score e métricas.

Tipos de registro (nunca misturados nas métricas):
- "simulado": palpite da plataforma acompanhado com stake fictícia;
- "nao_apostado": palpite anotado sem aposta (mede acerto, lucro hipotético);
- "apostado": aposta efetivamente feita pelo usuário;
- "automatico": recomendação gravada sozinha na consulta de odds (1 unidade, melhor odd). No banco é
  kind='simulado' com origin='auto', porque o CHECK de `kind` não muda sem recriar a tabela.
- "todos_palpites": os demais palpites do dia (um lado por linha), gravados junto; origin='auto_todas',
  fora do teto das indicações.

Também guarda as consultas de odds (`odds_snapshots`) para detectar mudança de linha.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

KINDS = ("simulado", "nao_apostado", "apostado")
AUTO_KIND = "automatico"
ALL_DAY_KIND = "todos_palpites"
STATUSES = ("pendente", "ganha", "perdida", "devolvida", "anulada")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS bets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    game_date TEXT NOT NULL,
    game_key TEXT NOT NULL,
    matchup TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('simulado','nao_apostado','apostado')),
    bet_type TEXT NOT NULL CHECK (bet_type IN ('player','game')),
    market TEXT NOT NULL,
    side TEXT NOT NULL,
    line REAL,
    selection TEXT NOT NULL,
    player_id INTEGER,
    team TEXT,
    odds REAL,
    bookmaker TEXT,
    probability REAL NOT NULL,
    expected_value REAL,
    grade TEXT,
    stake REAL NOT NULL CHECK (stake > 0),
    status TEXT NOT NULL DEFAULT 'pendente',
    result_value REAL,
    profit REAL,
    closing_odds REAL,
    settled_at TEXT,
    origin TEXT
);
CREATE TABLE IF NOT EXISTS odds_snapshots (
    captured_at TEXT NOT NULL,
    game_key TEXT NOT NULL,
    selection_key TEXT NOT NULL,
    bookmaker TEXT NOT NULL,
    line REAL,
    odds REAL NOT NULL,
    PRIMARY KEY (captured_at, selection_key, bookmaker)
);
"""


@contextmanager
def connect(path: str | Path) -> Iterator[sqlite3.Connection]:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=15)) as connection, connection:
        connection.row_factory = sqlite3.Row
        connection.executescript(_SCHEMA)
        if "origin" not in {row["name"] for row in connection.execute("PRAGMA table_info(bets)")}:
            connection.execute("ALTER TABLE bets ADD COLUMN origin TEXT")  # bancos de antes da coluna
        yield connection


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def add_bet(path: str | Path, bet: dict) -> int:
    if bet.get("kind") not in KINDS:
        raise ValueError(f"Tipo de registro inválido: {bet.get('kind')!r}")
    if bet.get("kind") == "apostado" and not bet.get("odds"):
        raise ValueError("Uma aposta realizada precisa da odd usada.")
    fields = (
        "game_date game_key matchup kind bet_type market side line selection player_id team odds "
        "bookmaker probability expected_value grade stake"
    ).split()
    values = [bet.get(name) for name in fields]
    with connect(path) as connection:
        cursor = connection.execute(
            f"INSERT INTO bets (created_at,{','.join(fields)}) VALUES (?{',?' * len(fields)})",
            [now_iso(), *values],
        )
        return int(cursor.lastrowid or 0)


def add_auto_bets(path: str | Path, bets: list[dict], daily_limit: int) -> int:
    """Grava as indicações do dia (a 1ª consulta vale), no máximo `daily_limit` por dia e uma por
    jogador/jogo e mercado mesmo entre consultas (outra consulta não grava o lado oposto).
    Devolve quantas entraram."""
    fields = (
        "game_date game_key matchup bet_type market side line selection player_id team odds "
        "bookmaker probability expected_value grade stake"
    ).split()
    added = 0
    with connect(path) as connection:
        for bet in bets:
            (stored,) = connection.execute(
                "SELECT COUNT(*) FROM bets WHERE origin='auto' AND game_date=?", (bet["game_date"],)
            ).fetchone()
            if (
                stored >= daily_limit
                or connection.execute(
                    "SELECT 1 FROM bets WHERE origin='auto' AND game_key=? AND market=? AND player_id IS ?",
                    (bet["game_key"], bet["market"], bet.get("player_id")),
                ).fetchone()
            ):
                continue
            connection.execute(
                f"INSERT INTO bets (created_at,kind,origin,{','.join(fields)}) "
                f"VALUES (?,'simulado','auto'{',?' * len(fields)})",
                [now_iso(), *(bet.get(name) for name in fields)],
            )
            added += 1
    return added


def add_all_day_bets(path: str | Path, bets: list[dict]) -> int:
    """Grava todos os palpites do dia em Automáticas (origin='auto_todas'), sem repetir a mesma aposta
    nem uma indicação já gravada. Devolve quantas entraram."""
    fields = (
        "game_date game_key matchup bet_type market side line selection player_id team odds "
        "bookmaker probability expected_value grade stake"
    ).split()
    added = 0
    with connect(path) as connection:
        for bet in bets:
            if connection.execute(
                "SELECT 1 FROM bets WHERE origin IN ('auto','auto_todas') AND game_key=? AND market=? "
                "AND player_id IS ? AND line IS ? AND side=? AND selection=?",
                (
                    bet["game_key"],
                    bet["market"],
                    bet.get("player_id"),
                    bet.get("line"),
                    bet["side"],
                    bet["selection"],
                ),
            ).fetchone():
                continue
            connection.execute(
                f"INSERT INTO bets (created_at,kind,origin,{','.join(fields)}) "
                f"VALUES (?,'simulado','auto_todas'{',?' * len(fields)})",
                [now_iso(), *(bet.get(name) for name in fields)],
            )
            added += 1
    return added


def list_bets(path: str | Path, kind: str | None = None) -> pd.DataFrame:
    with connect(path) as connection:
        frame = pd.read_sql_query("SELECT * FROM bets ORDER BY game_date, id", connection)
    frame.loc[frame["origin"].eq("auto"), "kind"] = AUTO_KIND
    frame.loc[frame["origin"].eq("auto_todas"), "kind"] = ALL_DAY_KIND
    return frame.loc[frame["kind"].eq(kind)].reset_index(drop=True) if kind else frame


def update_bet(
    path: str | Path, bet_id: int, *, closing_odds: float | None = None, kind: str | None = None
) -> None:
    if closing_odds is not None and closing_odds <= 1:
        raise ValueError("Odd de fechamento inválida.")
    if kind is not None and kind not in KINDS:
        raise ValueError(f"Tipo de registro inválido: {kind!r}")
    with connect(path) as connection:
        if closing_odds is not None:
            connection.execute("UPDATE bets SET closing_odds=? WHERE id=?", (closing_odds, bet_id))
        if kind is not None:
            connection.execute("UPDATE bets SET kind=? WHERE id=?", (kind, bet_id))


def delete_bet(path: str | Path, bet_id: int) -> None:
    with connect(path) as connection:
        connection.execute("DELETE FROM bets WHERE id=?", (bet_id,))


def _outcome(value: float, line: float | None, side: str) -> str:
    if line is None:
        raise ValueError("Mercado de linha sem linha registrada.")
    if value == line:
        return "devolvida"
    won = value > line if side == "Over" else value < line
    return "ganha" if won else "perdida"


def index_by_day(frame: pd.DataFrame, key: str) -> pd.DataFrame:
    """Uma linha por (chave, dia AAAA-MM-DD): a liquidação busca cada palpite sem varrer a tabela."""
    if frame.empty:
        return frame
    day = frame["game_date"].dt.strftime("%Y-%m-%d")
    return frame.assign(_day=day).drop_duplicates([key, "_day"]).set_index([key, "_day"])


def resolve(
    bet: Mapping[str, Any],
    players: pd.DataFrame,
    teams: pd.DataFrame,
    aliases: Mapping[int, int] | None = None,
) -> tuple[str, float | None] | None:
    """Status e valor real de um palpite; `None` = box score ainda não chegou.

    `players` e `teams` vêm de `index_by_day` (por `player_id` e por `team`). `aliases` leva o ID
    provisório (negativo) ao oficial: depois da reconciliação o box score só existe com o oficial.
    """
    day, team_key = bet["game_date"], (bet["team"], bet["game_date"])
    if bet["bet_type"] == "player":
        player = (aliases or {}).get(bet["player_id"], bet["player_id"])
        if (player, day) in players.index:
            value = float(players.loc[(player, day), bet["market"]])
            return _outcome(value, bet["line"], bet["side"]), value
        return ("anulada", None) if team_key in teams.index else None  # o time jogou e o atleta não entrou
    if team_key not in teams.index:
        return None
    row = teams.loc[team_key]
    margin = float(row["pts"] - row["opp_pts"])
    if bet["market"] == "moneyline":
        return ("ganha" if margin > 0 else "perdida"), margin
    if bet["market"] == "spread":
        # line = handicap do time (ex.: −4,5): cobre se margem + handicap > 0.
        covered = margin + float(bet["line"])
        return ("devolvida" if covered == 0 else "ganha" if covered > 0 else "perdida"), margin
    value = float(row["pts"] + row["opp_pts"]) if bet["market"] == "total" else float(row["pts"])
    return _outcome(value, bet["line"], bet["side"]), value


def _profit(status: str, stake: float, odds: float | None) -> float | None:
    if status in {"devolvida", "anulada"}:
        return 0.0
    if odds is None:
        return None  # sem odd não há lucro em dinheiro, só acerto
    return stake * (odds - 1) if status == "ganha" else -stake


def settle_bets(
    path: str | Path,
    player_history: pd.DataFrame,
    team_games: pd.DataFrame,
    today: str,
    aliases: Mapping[int, int] | None = None,
) -> int:
    """Liquida apostas pendentes de dias já encerrados. Devolve quantas mudaram."""
    changed = 0
    with connect(path) as connection:
        pending = connection.execute(
            "SELECT * FROM bets WHERE status='pendente' AND game_date < ?", (today,)
        ).fetchall()
        if not pending:
            return 0
        players, teams = index_by_day(player_history, "player_id"), index_by_day(team_games, "team")
        for bet in pending:
            result = resolve(bet, players, teams, aliases)
            if result is None:
                continue  # jogo ainda não está no banco
            status, value = result
            # status='pendente' de novo: dois pedidos simultâneos não liquidam o mesmo registro duas vezes.
            changed += connection.execute(
                "UPDATE bets SET status=?, result_value=?, profit=?, settled_at=? "
                "WHERE id=? AND status='pendente'",
                (status, value, _profit(status, bet["stake"], bet["odds"]), now_iso(), bet["id"]),
            ).rowcount
    return changed


def _group_metrics(rows: pd.DataFrame) -> dict:
    settled = rows.loc[rows["status"].isin(["ganha", "perdida"])]
    priced = rows.loc[rows["profit"].notna() & rows["status"].ne("pendente")]
    staked = float(priced.loc[priced["status"].ne("anulada"), "stake"].sum())
    profit = float(priced["profit"].sum())
    return {
        "bets": int(len(rows)),
        "settled": int(len(settled)),
        "wins": int(settled["status"].eq("ganha").sum()),
        "win_rate": float(settled["status"].eq("ganha").mean()) if len(settled) else None,
        "staked": staked,
        "profit": profit,
        # Yield = lucro ÷ total apostado; aqui ROI e yield coincidem (base = stakes).
        "roi": profit / staked if staked else None,
        "avg_odds": float(rows["odds"].mean()) if rows["odds"].notna().any() else None,
        "avg_expected_value": float(rows["expected_value"].mean())
        if rows["expected_value"].notna().any()
        else None,
    }


def metrics(bets: pd.DataFrame, focus: str | None = None) -> dict:
    """Métricas por tipo de registro, mercado, faixa de odd, jogador e evolução do lucro.

    `focus` restringe mercado, faixa de odd, jogador e CLV a um tipo: as automáticas são centenas por dia
    e engoliriam as apostas reais nessas tabelas.
    """
    if bets.empty:
        return {
            "by_kind": {},
            "by_market": [],
            "by_odds_band": [],
            "by_player": [],
            "cumulative": [],
            "clv": None,
        }
    data = bets.copy()
    by_kind = {kind: _group_metrics(rows) for kind, rows in data.groupby("kind")}
    cumulative_source = data
    if focus:
        data = data.loc[data["kind"].eq(focus)]
    by_market = [{"market": m, **_group_metrics(r)} for m, r in data.groupby("market")]
    bands = pd.cut(data["odds"], [1.0, 1.5, 1.8, 2.1, 2.6, 4.0, np.inf], right=False)
    by_odds_band = [
        {"band": str(band), **_group_metrics(rows)} for band, rows in data.groupby(bands, observed=True)
    ]
    players = data.loc[data["bet_type"].eq("player")]
    by_player = sorted(
        ({"player": p, **_group_metrics(r)} for p, r in players.groupby("selection")),
        key=lambda row: row["profit"],
        reverse=True,
    )[:15]
    settled = cumulative_source.loc[
        cumulative_source["profit"].notna() & cumulative_source["status"].ne("pendente")
    ].sort_values(["settled_at", "id"])
    cumulative: list[dict] = []
    for kind, rows in settled.groupby("kind"):
        running = rows["profit"].cumsum()
        cumulative.extend(
            {"kind": kind, "n": i + 1, "date": d, "profit": float(v)}
            for i, (d, v) in enumerate(zip(rows["game_date"], running, strict=True))
        )
    # CLV: quanto a odd pega superou a de fechamento (odd / fechamento − 1).
    with_close = data.loc[data["closing_odds"].notna() & data["odds"].notna()]
    clv = (
        {
            "bets": int(len(with_close)),
            "average": float((with_close["odds"] / with_close["closing_odds"] - 1).mean()),
        }
        if len(with_close)
        else None
    )
    return {
        "by_kind": by_kind,
        "by_market": by_market,
        "by_odds_band": by_odds_band,
        "by_player": by_player,
        "cumulative": cumulative,
        "clv": clv,
    }


def save_odds_snapshot(path: str | Path, quotes: list[dict]) -> None:
    stamp = now_iso()
    with connect(path) as connection:
        connection.executemany(
            "INSERT OR REPLACE INTO odds_snapshots VALUES (?,?,?,?,?,?)",
            [
                (stamp, q["game_key"], q["selection_key"], q["bookmaker"], q.get("line"), q["odds"])
                for q in quotes
            ],
        )


def line_movements(path: str | Path, game_keys: list[str]) -> dict[str, dict]:
    """Primeira e última cotação de cada seleção/casa; marca mudança de linha ou de odd ≥ 5%."""
    if not game_keys:
        return {}
    with connect(path) as connection:
        rows = pd.read_sql_query(
            f"SELECT * FROM odds_snapshots WHERE game_key IN ({','.join('?' * len(game_keys))}) "
            "ORDER BY captured_at",
            connection,
            params=game_keys,
        )
    result = {}
    for (selection, book), group in rows.groupby(["selection_key", "bookmaker"]):
        first, last = group.iloc[0], group.iloc[-1]
        moved = (first["line"] != last["line"] and pd.notna(first["line"])) or abs(
            last["odds"] / first["odds"] - 1
        ) >= 0.05
        result[f"{selection}|{book}"] = {
            "first_line": first["line"],
            "last_line": last["line"],
            "first_odds": float(first["odds"]),
            "last_odds": float(last["odds"]),
            "first_at": first["captured_at"],
            "last_at": last["captured_at"],
            "moved": bool(moved),
        }
    return result
