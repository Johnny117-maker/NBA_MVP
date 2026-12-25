"""Mercados de jogador: definição, histórico, probabilidade contra uma linha e perfil."""

from __future__ import annotations

import math
import sqlite3
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ..player_metrics import add_efficiency_metrics
from ..prop_probability import count_distribution


@dataclass(frozen=True)
class PropMarket:
    key: str
    label: str
    columns: tuple[str, ...]
    odds_api_key: str
    min_season_mean: float  # abaixo disso o mercado não é analisado para o jogador


PROP_MARKETS: dict[str, PropMarket] = {
    m.key: m
    for m in (
        PropMarket("pts", "Pontos", ("pts",), "player_points", 6.0),
        PropMarket("reb", "Rebotes", ("reb",), "player_rebounds", 2.0),
        PropMarket("ast", "Assistências", ("ast",), "player_assists", 1.5),
        PropMarket("pr", "Pontos + Rebotes", ("pts", "reb"), "player_points_rebounds", 8.0),
        PropMarket("pa", "Pontos + Assistências", ("pts", "ast"), "player_points_assists", 8.0),
        PropMarket("ra", "Rebotes + Assistências", ("reb", "ast"), "player_rebounds_assists", 3.5),
        PropMarket("pra", "PRA", ("pts", "reb", "ast"), "player_points_rebounds_assists", 10.0),
        PropMarket("stl", "Roubos", ("stl",), "player_steals", 0.6),
        PropMarket("blk", "Tocos", ("blk",), "player_blocks", 0.5),
        PropMarket("tov", "Erros (turnovers)", ("tov",), "player_turnovers", 1.0),
        PropMarket("fg3m", "Cestas de 3", ("fg3m",), "player_threes", 0.8),
    )
}
ODDS_API_TO_MARKET = {m.odds_api_key: m.key for m in PROP_MARKETS.values()}

_BASE_COLUMNS = (
    "game_id,player_id,player_name,team,opponent,is_home,game_date,season,minutes,"
    "pts,reb,ast,stl,blk,tov,fg3m,fga,fta,fgm,oreb,dreb,pf,fg3a,ftm"
)


def add_market_columns(history: pd.DataFrame) -> pd.DataFrame:
    """Colunas dos mercados combinados (PRA etc.) somadas por jogo."""
    frame = history.copy()
    for market in PROP_MARKETS.values():
        if len(market.columns) > 1:
            frame[market.key] = frame[list(market.columns)].sum(axis=1)
    return frame


def load_market_history(db_path: str | Path, limit: int = 60_000) -> pd.DataFrame:
    """Histórico jogador-partida com minutos > 0, colunas de mercado e uso ofensivo."""
    if not Path(db_path).exists():
        return pd.DataFrame()
    with closing(sqlite3.connect(db_path, timeout=15)) as connection:
        exists = connection.execute("SELECT 1 FROM sqlite_master WHERE name='player_game_stats'").fetchone()
        if not exists:
            return pd.DataFrame()
        rows = pd.read_sql_query(
            f"SELECT {_BASE_COLUMNS} FROM player_game_stats WHERE minutes > 0 "
            "ORDER BY game_date DESC, game_id DESC LIMIT ?",
            connection,
            params=(limit,),
        )
    if rows.empty:
        return rows
    rows["game_date"] = pd.to_datetime(rows["game_date"])
    rows = add_efficiency_metrics(rows)
    return add_market_columns(rows).sort_values(["game_date", "game_id"]).reset_index(drop=True)


def player_market_prior(
    player_history: pd.DataFrame, market: str, season: str, before: pd.Timestamp
) -> dict | None:
    """Média e dispersão esperadas para o próximo jogo, só com jogos anteriores a `before`.

    Taxa por minuto 60% recente / 40% temporada, minutos esperados e binomial negativa, para
    qualquer coluna de mercado. Fonte única: `prop_model.player_prior` (Streamlit) delega para cá.
    """
    rows = player_history.loc[player_history["game_date"].lt(before)].tail(40)
    if len(rows) < 3:
        return None
    current = rows.loc[rows["season"].eq(season)]
    if current.empty or (before - current["game_date"].max()).days > 14:
        return None
    recent = current.tail(5)
    previous = rows.loc[~rows["season"].eq(season)].tail(10)
    rate_recent = float(recent[market].sum() / recent["minutes"].sum())
    rate_season = float(current[market].sum() / current["minutes"].sum())
    expected_minutes = float(0.7 * recent["minutes"].mean() + 0.3 * current["minutes"].mean())
    rate = 0.6 * rate_recent + 0.4 * rate_season
    reference_mean = float(current[market].mean())
    if not previous.empty:
        weight = min(1.0, len(current) / 5)
        rate = weight * rate + (1 - weight) * float(previous[market].sum() / previous["minutes"].sum())
        reference_mean = weight * reference_mean + (1 - weight) * float(previous[market].mean())
        expected_minutes = weight * expected_minutes + (1 - weight) * float(previous["minutes"].mean())
    expected_minutes = float(np.clip(expected_minutes, 0, 48))
    rate = max(rate, 0.001)
    mean = rate * expected_minutes
    tail = rows.tail(20)
    normalized = tail[market] / tail["minutes"] * expected_minutes
    variance = max(float(normalized.var(ddof=1)), mean * 1.3, mean + 0.1)
    shape = float(np.clip(mean * mean / (variance - mean), 1.0, 60.0))
    return {
        "mean": mean,
        "rate": rate,
        "minutes": expected_minutes,
        "shape": shape,
        "season_mean": float(current[market].mean()),
        "reference_mean": reference_mean,
        "recent_mean": float(recent[market].mean()),
        "season_games": len(current),
        "history_games": len(rows),
        "last_game": current["game_date"].max().date().isoformat(),
    }


def side_probabilities(mean: float, shape: float, line: float) -> dict[str, float]:
    """P(over), P(under) e P(empate) de uma contagem binomial negativa contra a linha."""
    if not math.isfinite(line) or line < 0:
        raise ValueError(f"Linha inválida: {line!r}")
    distribution = count_distribution(mean, shape)
    over = float(distribution.sf(math.floor(line)))
    under = float(distribution.cdf(math.ceil(line) - 1))
    push = max(0.0, 1.0 - over - under)
    low, high = (float(distribution.ppf(q)) for q in (0.1, 0.9))
    return {"over": over, "under": under, "push": push, "low": low, "high": high}


def player_profile(
    player_history: pd.DataFrame,
    market: str,
    opponent: str | None = None,
    games: int | None = 15,
    shooting: bool = False,
) -> dict:
    """Médias (temporada, 5, 10, 15), desvio, consistência e confronto, sem projeção.

    `recent` traz os últimos `games` jogos da temporada (None = todos); `shooting` acrescenta mando e
    arremessos por jogo (só no detalhe: no quadro o perfil vai em cada card e pesaria ~3 MB).
    """
    rows = player_history.sort_values("game_date")
    season = rows["season"].iloc[-1]
    current = rows.loc[rows["season"].eq(season)]
    values = current[market].astype(float)

    def mean_last(n: int) -> float | None:
        return float(values.tail(n).mean()) if len(values) else None

    std = float(values.std(ddof=1)) if len(values) > 1 else None
    season_mean = float(values.mean()) if len(values) else None
    # Consistência: 1 − coeficiente de variação, limitado a [0, 1].
    consistency = float(np.clip(1 - std / season_mean, 0, 1)) if std is not None and season_mean else None
    versus = rows.loc[rows["opponent"].eq(opponent)] if opponent else rows.iloc[:0]
    usage = current["usage_pct"].tail(10) if "usage_pct" in current else pd.Series(dtype=float)
    return {
        "season": season,
        "season_games": int(len(values)),
        "season_mean": season_mean,
        "season_median": float(values.median()) if len(values) else None,
        "last5": mean_last(5),
        "last10": mean_last(10),
        "last15": mean_last(15),
        "std": std,
        "consistency": consistency,
        "minutes_last10": float(current["minutes"].tail(10).mean()) if len(current) else None,
        "usage_last10": float(usage.mean()) if usage.notna().any() else None,
        "vs_opponent_mean": float(versus[market].mean()) if len(versus) else None,
        "vs_opponent_games": int(len(versus)),
        "recent": [
            {
                "date": g.game_date.date().isoformat(),
                "opponent": g.opponent,
                "value": float(getattr(g, market)),
                "minutes": float(g.minutes),
            }
            | ({k: _int_or_none(getattr(g, k, None)) for k in _GAME_EXTRAS} if shooting else {})
            for g in (current if games is None else current.tail(games)).itertuples(index=False)
        ],
    }


# Campos do jogo para o tooltip do game log (arremessos e mando).
_GAME_EXTRAS = ("is_home", "fgm", "fga", "fg3m", "fg3a", "ftm", "fta")


def _int_or_none(value: Any) -> int | None:
    return None if value is None or pd.isna(value) else int(value)


MIN_TEAMMATE_MINUTES = 12.0  # abaixo disso a ausência do companheiro quase não muda a rotação


def game_context(player_history: pd.DataFrame, history: pd.DataFrame) -> tuple[list[dict], list[dict]]:
    """Descanso do time e companheiros ausentes em cada jogo da temporada, e a lista de companheiros.

    Ausente = sem minutos no jogo. Só conta depois da estreia pelo time e, se saiu, até o último jogo
    por ele: quem foi trocado não é desfalque antes de chegar nem depois de sair.
    """
    rows = player_history.sort_values("game_date")
    current = rows.loc[rows["season"].eq(rows["season"].iloc[-1])]
    player_id, team = current["player_id"].iloc[-1], current["team"].iloc[-1]
    season = history.loc[history["season"].eq(current["season"].iloc[-1])].sort_values("game_date")

    rest: dict[tuple[str, str], float] = {}
    schedule = season.loc[season["team"].isin(current["team"].unique())].drop_duplicates(["team", "game_id"])
    for name, games in schedule.groupby("team"):
        days = games["game_date"].diff().dt.days - 1
        rest.update({(name, game_id): d for game_id, d in zip(games["game_id"], days, strict=True)})

    latest_team = season.groupby("player_id")["team"].last()
    mine = current.loc[current["team"].eq(team)]
    absent: dict[str, list[int]] = {}
    teammates = []
    for pid, games in season.loc[season["team"].eq(team)].groupby("player_id"):
        minutes = float(games["minutes"].mean())
        if pid == player_id or minutes < MIN_TEAMMATE_MINUTES:
            continue
        missed = mine.loc[
            mine["game_date"].gt(games["game_date"].min()) & ~mine["game_id"].isin(games["game_id"])
        ]
        if latest_team[pid] != team:
            missed = missed.loc[missed["game_date"].lt(games["game_date"].max())]
        if missed.empty:
            continue
        for game_id in missed["game_id"]:
            absent.setdefault(game_id, []).append(int(pid))
        teammates.append(
            {
                "player_id": int(pid),
                "player_name": games["player_name"].iloc[-1],
                "missed": len(missed),
                "minutes": minutes,
            }
        )
    games_context = [
        {"rest_days": _int_or_none(rest.get((g.team, g.game_id))), "absent": absent.get(g.game_id, [])}
        for g in current.itertuples(index=False)
    ]
    return games_context, sorted(teammates, key=lambda t: -t["minutes"])


def games_by_season(
    player_history: pd.DataFrame, history: pd.DataFrame, market: str
) -> tuple[list[dict], list[dict]]:
    """Jogos do jogador com contexto, uma temporada por vez, e desfalques somados do elenco atual."""
    games: list[dict] = []
    found: dict[int, dict] = {}
    for season, rows in player_history.groupby("season"):
        season_history = history.loc[history["season"].eq(season)]
        context, teammates = game_context(rows, season_history)
        recent = player_profile(rows, market, games=None, shooting=True)["recent"]
        games += [g | extra for g, extra in zip(recent, context, strict=True)]
        for mate in teammates:  # temporadas em ordem: ficam o nome e os minutos da mais recente
            missed = found.get(mate["player_id"], {}).get("missed", 0)
            found[mate["player_id"]] = mate | {"missed": mate["missed"] + missed}
    if not games:
        return [], []
    latest = history.loc[history["season"].eq(history["season"].max())].sort_values("game_date")
    team = player_history.sort_values("game_date")["team"].iloc[-1]
    squad = latest.groupby("player_id")["team"].last().eq(team)
    teammates = [m for pid, m in found.items() if squad.get(pid, False)]
    return games, sorted(teammates, key=lambda m: -m["minutes"])


def filter_games(
    games: Sequence[dict],
    venue: str | None = None,
    versus: str | None = None,
    rest: str | None = None,
    min_minutes: float = 0,
    without: Sequence[int] = (),
) -> list[dict]:
    """Jogos que atendem a todos os filtros. `rest`: b2b (0 dia), 1 ou 2+; sem jogo anterior fica fora."""

    def rest_group(days: int | None) -> str | None:
        return None if days is None else "b2b" if days <= 0 else "1" if days == 1 else "2+"

    return [
        g
        for g in games
        if (venue is None or g["is_home"] == int(venue == "home"))
        and (versus is None or g["opponent"] == versus)
        and (rest is None or rest_group(g["rest_days"]) == rest)
        and g["minutes"] >= min_minutes
        and set(without) <= set(g["absent"])
    ]


HIT_RATE_WINDOWS: tuple[tuple[str, int | None], ...] = (
    ("L5", 5),
    ("L10", 10),
    ("L15", 15),
    ("L30", 30),
    ("Temporada", None),
)


def hit_rates(values: Sequence[float], line: float) -> list[dict]:
    """Over/Under/Push de cada janela contra uma linha (valores em ordem cronológica).

    Frequência observada, não probabilidade: não ajusta adversário, minutos nem amostra pequena.
    """
    rows = []
    for label, n in HIT_RATE_WINDOWS:
        window = values if n is None else values[-n:]  # janela maior que o histórico = todos os jogos
        series = pd.Series(window, dtype=float)
        rows.append(
            {
                "window": label,
                "games": len(window),
                "over": int((series > line).sum()),
                "under": int((series < line).sum()),
                "push": int((series == line).sum()),
                "mean": float(series.mean()) if len(series) else None,
                "median": float(series.median()) if len(series) else None,
            }
        )
    return rows
