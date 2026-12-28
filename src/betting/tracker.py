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
from collections.abc import Collection, Iterator, Mapping
from contextlib import closing, contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ..entity_ids import normalized_name
from .odds import no_vig_probabilities

KINDS = ("simulado", "nao_apostado", "apostado")
AUTO_KIND = "automatico"
ALL_DAY_KIND = "todos_palpites"
MAIN_MARKETS = ("pts", "reb", "ast")
OTHER_MARKETS = "outros"  # no filtro por mercado: tudo o que não é `MAIN_MARKETS`
GROUPS = ("Esperado", "Vantagem", "Sem vantagem", "Alto risco")  # ver `pick_group`
STATUSES = ("pendente", "ganha", "perdida", "devolvida", "anulada")

_SNAPSHOT_TABLE = """
CREATE TABLE IF NOT EXISTS odds_snapshots (
    captured_at TEXT NOT NULL,
    game_key TEXT NOT NULL,
    selection_key TEXT NOT NULL,
    bookmaker TEXT NOT NULL,
    line REAL,
    odds REAL NOT NULL,
    PRIMARY KEY (captured_at, game_key, selection_key, bookmaker, line)
);
"""
_SNAPSHOT_INDEX = "CREATE INDEX IF NOT EXISTS odds_snapshots_game ON odds_snapshots(game_key, selection_key);"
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
    origin TEXT,
    closing_fair REAL,
    closing_minutes INTEGER,
    pinnacle_fair REAL
);
"""


def _snapshot_key(connection: sqlite3.Connection) -> set[str]:
    return {row["name"] for row in connection.execute("PRAGMA table_info(odds_snapshots)") if row["pk"]}


def _widen_snapshot_key(connection: sqlite3.Connection) -> None:
    """Bancos de antes de 25/12/2026: a chave sem jogo e linha fazia uma cotação apagar a outra."""
    connection.execute("BEGIN IMMEDIATE")
    if "line" not in _snapshot_key(connection):  # outro processo pode ter migrado enquanto este esperava
        connection.execute("ALTER TABLE odds_snapshots RENAME TO odds_snapshots_old")
        connection.execute(_SNAPSHOT_TABLE)
        columns = "captured_at,game_key,selection_key,bookmaker,line,odds"
        connection.execute(f"INSERT INTO odds_snapshots ({columns}) SELECT {columns} FROM odds_snapshots_old")
        connection.execute("DROP TABLE odds_snapshots_old")
    connection.commit()


@contextmanager
def connect(path: str | Path) -> Iterator[sqlite3.Connection]:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=15)) as connection, connection:
        connection.row_factory = sqlite3.Row
        connection.executescript(_SCHEMA + _SNAPSHOT_TABLE + _SNAPSHOT_INDEX)
        existing = {row["name"] for row in connection.execute("PRAGMA table_info(bets)")}
        for name, kind in (
            ("origin", "TEXT"),
            ("closing_fair", "REAL"),
            ("closing_minutes", "INTEGER"),
            ("pinnacle_fair", "REAL"),
        ):
            if name not in existing:  # bancos de antes da coluna
                connection.execute(f"ALTER TABLE bets ADD COLUMN {name} {kind}")
        if "line" not in _snapshot_key(connection):
            _widen_snapshot_key(connection)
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


def is_registered(path: str | Path, bet: dict) -> bool:
    """Já existe um registro manual pendente do mesmo tipo e do mesmo palpite?"""
    keys = "kind game_key market side line player_id team".split()
    with connect(path) as connection:
        return (
            connection.execute(
                "SELECT 1 FROM bets WHERE origin IS NULL AND status='pendente' AND "
                + " AND ".join(f"{key} IS ?" for key in keys),
                [bet.get(key) for key in keys],
            ).fetchone()
            is not None
        )


def add_auto_bets(path: str | Path, bets: list[dict], daily_limit: int, game_limit: int) -> int:
    """Grava as indicações do dia (a 1ª consulta vale). Os limites valem entre consultas: `daily_limit`
    por dia, `game_limit` por jogo, uma por jogador e, nos mercados de jogo, uma por mercado.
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
            in_game, repeated = connection.execute(
                "SELECT COUNT(*), TOTAL(player_id IS ? AND (player_id IS NOT NULL OR market=?)) "
                "FROM bets WHERE origin='auto' AND game_key=?",
                (bet.get("player_id"), bet["market"], bet["game_key"]),
            ).fetchone()
            if stored >= daily_limit or in_game >= game_limit or repeated:
                continue
            connection.execute(
                f"INSERT INTO bets (created_at,kind,origin,{','.join(fields)}) "
                f"VALUES (?,'simulado','auto'{',?' * len(fields)})",
                [now_iso(), *(bet.get(name) for name in fields)],
            )
            added += 1
    return added


def add_all_day_bets(path: str | Path, bets: list[dict]) -> int:
    """Grava todos os palpites do dia em Automáticas (origin='auto_todas'), um lado por linha mesmo
    entre consultas (vale o 1º gravado) e sem repetir uma indicação. Devolve quantas entraram."""
    fields = (
        "game_date game_key matchup bet_type market side line selection player_id team odds "
        "bookmaker probability expected_value grade stake"
    ).split()
    added = 0
    with connect(path) as connection:
        for bet in bets:
            if connection.execute(
                "SELECT 1 FROM bets WHERE origin IN ('auto','auto_todas') AND game_key=? AND market=? "
                "AND player_id IS ? AND ABS(line) IS ABS(?)",  # handicap ±linha é a mesma linha
                (bet["game_key"], bet["market"], bet.get("player_id"), bet.get("line")),
            ).fetchone():
                continue
            connection.execute(
                f"INSERT INTO bets (created_at,kind,origin,{','.join(fields)}) "
                f"VALUES (?,'simulado','auto_todas'{',?' * len(fields)})",
                [now_iso(), *(bet.get(name) for name in fields)],
            )
            added += 1
    return added


def pick_group(chance: float, odds: float | None) -> str | None:
    """Grupo do palpite pela regra do LazyEdge (conferida em 49 de 49 props dele em 2026-12-28). Alto risco: o
    preço espera que ele perca (odd acima de 2,00). Esperado: chance de 60% ou mais. Dos demais, Vantagem
    quando a chance passa do acerto que empata em 1 ponto ou mais. Sem odd não há grupo."""
    if not odds or pd.isna(odds):
        return None
    if odds > 2:
        return "Alto risco"
    if chance >= 0.6:
        return "Esperado"
    return "Vantagem" if round(chance - 1 / odds, 4) >= 0.01 else "Sem vantagem"


def list_bets(
    path: str | Path,
    kind: str | None = None,
    start: date | None = None,
    end: date | None = None,
    markets: Collection[str] = (),
    groups: Collection[str] = (),
    sides: Collection[str] = (),
) -> pd.DataFrame:
    """Registros por data do jogo (`start` e `end` inclusive), mercado, grupo e lado; sem filtro, todos."""
    with connect(path) as connection:
        frame = pd.read_sql_query("SELECT * FROM bets ORDER BY game_date, id", connection)
    frame.loc[frame["origin"].eq("auto"), "kind"] = AUTO_KIND
    frame.loc[frame["origin"].eq("auto_todas"), "kind"] = ALL_DAY_KIND
    frame["group"] = [pick_group(p, o) for p, o in zip(frame["probability"], frame["odds"], strict=True)]
    if start:
        frame = frame.loc[frame["game_date"].ge(start.isoformat())]
    if end:
        frame = frame.loc[frame["game_date"].le(end.isoformat())]
    if markets:
        group = frame["market"].where(frame["market"].isin(MAIN_MARKETS), OTHER_MARKETS)
        frame = frame.loc[group.isin(markets)]
    if groups:
        frame = frame.loc[frame["group"].isin(groups)]
    if sides:
        frame = frame.loc[frame["side"].isin(sides)]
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
            # Odd digitada à mão: a chance sem margem e o horário da cotação automática não valem mais.
            connection.execute(
                "UPDATE bets SET closing_odds=?, closing_fair=NULL, closing_minutes=NULL WHERE id=?",
                (closing_odds, bet_id),
            )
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
    called_off: Collection[str] = (),
) -> tuple[str, float | None] | None:
    """Status e valor real de um palpite; `None` = box score ainda não chegou.

    `players` e `teams` vêm de `index_by_day` (por `player_id` e por `team`). `aliases` leva o ID
    provisório (negativo) ao oficial: depois da reconciliação o box score só existe com o oficial.
    `called_off`: jogos que não aconteceram (`called_off_games`); sem box score, o palpite é anulado.
    """
    day, team_key = bet["game_date"], (bet["team"], bet["game_date"])
    if bet["bet_type"] == "player":
        player = (aliases or {}).get(bet["player_id"], bet["player_id"])
        if (player, day) in players.index:
            value = float(players.loc[(player, day), bet["market"]])
            return _outcome(value, bet["line"], bet["side"]), value
        # O time jogou e o atleta não entrou, ou o jogo não aconteceu.
        return ("anulada", None) if team_key in teams.index or bet["game_key"] in called_off else None
    if team_key not in teams.index:
        return ("anulada", None) if bet["game_key"] in called_off else None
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
    called_off: Collection[str] = (),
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
            result = resolve(bet, players, teams, aliases, called_off)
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


def _selection_keys(bet: Mapping[str, Any]) -> tuple[str, str, float | None]:
    """Chaves da seleção e do lado contrário em `odds_snapshots`, e a linha do lado contrário."""
    market, side, line = bet["market"], bet["side"], bet["line"]
    other = {"Over": "Under", "Under": "Over"}.get(side)
    if bet["bet_type"] == "player":
        name = normalized_name(bet["selection"])
        return f"{name}|{market}|{side}", f"{name}|{market}|{other}", line
    if market == "total":
        return f"total|{side}", f"total|{other}", line
    _, home, away = bet["game_key"].split(":")
    rival = away if bet["team"] == home else home
    return f"{market}|{bet['team']}", f"{market}|{rival}", None if line is None else -line


def fill_closing_odds(path: str | Path, kickoffs: Mapping[str, str]) -> int:
    """Odd de fechamento dos jogos já começados: a última cotação antes do início, na mesma casa e linha.

    Só vale cotação posterior ao registro da aposta. `closing_minutes` diz quanto tempo antes do jogo ela
    é: sem consulta perto do início, o fechamento é só aproximado. Nunca troca a odd digitada à mão.
    """
    now, filled = now_iso(), 0
    with connect(path) as connection:
        bets = connection.execute(
            "SELECT * FROM bets WHERE closing_odds IS NULL AND odds IS NOT NULL AND bookmaker IS NOT NULL"
        ).fetchall()
        for bet in bets:
            kickoff = pd.to_datetime(kickoffs.get(bet["game_key"]), utc=True, errors="coerce")
            if pd.isna(kickoff) or kickoff > pd.Timestamp(now):
                continue
            selection, other, other_line = _selection_keys(bet)
            quote = (
                "SELECT captured_at, odds FROM odds_snapshots WHERE game_key=? AND bookmaker=? "
                "AND selection_key=? AND line IS ? AND captured_at>? AND captured_at<? "
                "ORDER BY captured_at DESC LIMIT 1"
            )
            where = (bet["game_key"], bet["bookmaker"])
            start = kickoff.isoformat(timespec="seconds")
            last = connection.execute(
                quote, (*where, selection, bet["line"], bet["created_at"], start)
            ).fetchone()
            if last is None:
                continue
            rival = connection.execute(
                quote, (*where, other, other_line, bet["created_at"], start)
            ).fetchone()
            paired = rival is not None and rival["captured_at"] == last["captured_at"]
            fair = no_vig_probabilities(last["odds"], rival["odds"])[0] if paired else None
            minutes = int((kickoff - pd.Timestamp(last["captured_at"])).total_seconds() // 60)
            filled += connection.execute(
                "UPDATE bets SET closing_odds=?, closing_fair=?, closing_minutes=? "
                "WHERE id=? AND closing_odds IS NULL",
                (last["odds"], fair, minutes, bet["id"]),
            ).rowcount
    return filled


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


CLOSE_MINUTES = 60  # a última cotação só conta como fechamento na última hora antes do jogo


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
            "without_close": 0,
            "pinnacle": None,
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
    )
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
    # CLV: quanto a odd pega superou a de fechamento (odd / fechamento − 1). Cotação de horas antes não é
    # fechamento: quase sempre é a própria odd da aposta, e o CLV mediria só a margem da casa.
    usable = data["odds"].notna() & ~data["closing_minutes"].gt(CLOSE_MINUTES)  # digitada à mão: sem minutos
    with_close = data.loc[usable & data["closing_odds"].notna()]
    without_close = data["odds"].notna() & data["status"].ne("pendente") & ~data.index.isin(with_close.index)
    clv: dict[str, Any] | None = (
        {
            "bets": int(len(with_close)),
            "average": float((with_close["odds"] / with_close["closing_odds"] - 1).mean()),
        }
        if len(with_close)
        else None
    )
    # Sem margem: retorno esperado da odd pega se a chance real for a do fechamento. É a medida que vale:
    # a de cima já nasce perto de zero mesmo quando a aposta só paga a margem da casa.
    fair = data.loc[usable & data["closing_fair"].notna()]
    if clv is not None:
        clv["no_vig"] = (
            {
                "bets": int(len(fair)),
                "average": float((fair["odds"] * fair["closing_fair"] - 1).mean()),
                "median_minutes": float(fair["closing_minutes"].median()),
            }
            if len(fair)
            else None
        )
    # Retorno esperado se a chance real for a do fechamento da Pinnacle: automáticas e apostas reais
    # (`pinnacle_close`).
    sharp = data.loc[data["pinnacle_fair"].notna()]
    pinnacle: dict[str, Any] | None = None
    if len(sharp):
        from ..ml.registry import cluster_bootstrap

        value = sharp["odds"] * sharp["pinnacle_fair"] - 1
        pinnacle = {
            "bets": int(len(sharp)),
            "games": int(sharp["game_key"].nunique()),
            "average": float(value.mean()),
            "ci95": cluster_bootstrap(value.to_numpy(float), sharp["game_key"].to_numpy()),
        }
    return {
        "by_kind": by_kind,
        "by_market": by_market,
        "by_odds_band": by_odds_band,
        "by_player": by_player,
        "cumulative": cumulative,
        "clv": clv,
        "without_close": int(without_close.sum()),
        "pinnacle": pinnacle,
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


def line_movements(path: str | Path, game_keys: list[str]) -> dict[tuple[str, str, str], dict]:
    """Primeira e última cotação por (jogo, seleção, casa); marca mudança de linha ou de odd ≥ 5%.

    Com várias linhas na mesma consulta, parte da principal (odd mais perto de 2,00) e segue essa mesma
    linha; só quando a casa a retira compara com a principal da última consulta.
    """
    if not game_keys:
        return {}
    with connect(path) as connection:
        rows = pd.read_sql_query(
            f"SELECT * FROM odds_snapshots WHERE game_key IN ({','.join('?' * len(game_keys))})",
            connection,
            params=game_keys,
        )
    key = ["game_key", "selection_key", "bookmaker"]
    rows["gap"] = (1 / rows["odds"] - 0.5).abs()
    rows = rows.sort_values("gap", kind="stable")
    times = rows.groupby(key)["captured_at"]
    first = rows[rows["captured_at"].eq(times.transform("min"))].drop_duplicates(key)
    last = rows[rows["captured_at"].eq(times.transform("max"))]
    same_line = last.merge(first[[*key, "line"]], on=[*key, "line"])
    last = pd.concat([same_line, last]).drop_duplicates(key)
    result = {}
    for row in first.merge(last, on=key, suffixes=("_first", "_last")).to_dict("records"):
        moved = (row["line_first"] != row["line_last"] and pd.notna(row["line_first"])) or abs(
            row["odds_last"] / row["odds_first"] - 1
        ) >= 0.05
        result[row["game_key"], row["selection_key"], row["bookmaker"]] = {
            "first_line": row["line_first"],
            "last_line": row["line_last"],
            "first_odds": float(row["odds_first"]),
            "last_odds": float(row["odds_last"]),
            "first_at": row["captured_at_first"],
            "last_at": row["captured_at_last"],
            "moved": bool(moved),
        }
    return result
