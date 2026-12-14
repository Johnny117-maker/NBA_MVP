"""Estimativas experimentais de contagem, condicionadas aos minutos e ao jogo atual."""

from __future__ import annotations

import math
import sqlite3
from datetime import datetime
from pathlib import Path

import pandas as pd
from scipy.stats import nbinom

from .betting.grading import under_against_projection
from .live_types import LiveGame, LivePlayer, utc_now

PROP_LABELS = {"pts": "Pontos", "reb": "Rebotes", "ast": "Assistências"}


def load_prop_history(db_path: str | Path) -> pd.DataFrame:
    if not Path(db_path).exists():
        return pd.DataFrame()
    with sqlite3.connect(db_path, timeout=15) as connection:
        exists = connection.execute("SELECT 1 FROM sqlite_master WHERE name='player_game_stats'").fetchone()
        if not exists:
            return pd.DataFrame()
        rows = pd.read_sql_query(
            "SELECT player_id,player_name,team,game_date,season,minutes,pts,reb,ast "
            "FROM player_game_stats WHERE minutes > 0 ORDER BY game_date DESC,game_id DESC LIMIT 40000",
            connection,
        )
    rows["game_date"] = pd.to_datetime(rows["game_date"])
    return rows.sort_values("game_date")


def player_prior(history: pd.DataFrame, player_id: int, game: LiveGame, stat: str) -> dict | None:
    """Prior do jogador antes do jogo: o mesmo cálculo do quadro (`markets.player_market_prior`)."""
    from .betting.markets import player_market_prior

    rows = history.loc[history["player_id"].eq(player_id)]
    return player_market_prior(rows, stat, game.season, pd.Timestamp(game.day))


def conditional_prop(
    history: pd.DataFrame,
    player: LivePlayer,
    game: LiveGame,
    stat: str,
    line: float,
    now: datetime | None = None,
) -> dict | None:
    if stat not in PROP_LABELS or not math.isfinite(line) or line < 0 or player.canonical_id is None:
        return None
    prior = player_prior(history, player.canonical_id, game, stat)
    if prior is None:
        return None
    return _conditional_from_prior(prior, player, game, stat, line, now or utc_now())


def _conditional_from_prior(
    prior: dict, player: LivePlayer, game: LiveGame, stat: str, line: float, now: datetime
) -> dict | None:
    if not game.regular_season or game.state not in {"pre", "live"}:
        return None
    if game.state == "pre":
        kickoff = pd.to_datetime(game.kickoff, utc=True, errors="coerce")
        if pd.isna(kickoff) or kickoff.to_pydatetime() <= now:
            return None
    played = 0.0
    observed = 0
    remaining = prior["minutes"]
    if game.state == "live":
        if not game.fresh(now) or game.elapsed is None or game.remaining is None or game.elapsed <= 0:
            return None
        actual = player.stats.get(stat)
        if (
            actual is None
            or player.minutes is None
            or not math.isfinite(player.minutes)
            or not math.isfinite(float(actual))
            or actual < 0
            or actual != int(actual)
            or player.minutes <= 0
            or player.minutes > game.elapsed + 0.1
        ):
            return None
        played, observed = float(player.minutes), int(actual)
        # Ocupação da quadra: combina rotação recente e utilização nesta partida.
        live_weight = min(0.8, game.elapsed / 48)
        occupation = (1 - live_weight) * prior["minutes"] / 48 + live_weight * played / game.elapsed
        remaining = min(
            game.remaining,
            max(0.0, occupation * game.remaining),
            max(0.0, game.elapsed + game.remaining - played),
        )
        if player.ejected:
            remaining = 0.0
    shape = prior["shape"] + observed
    rate = prior["shape"] / prior["rate"] + played
    if remaining <= 0:
        over, under, push = float(observed > line), float(observed < line), float(observed == line)
        low = high = mean = float(observed)
    else:
        distribution = nbinom(shape, rate / (rate + remaining))
        over = float(distribution.sf(math.floor(line - observed)))
        under = float(distribution.cdf(math.ceil(line - observed) - 1))
        push = max(0.0, 1.0 - over - under)
        mean = observed + float(distribution.mean())
        low, high = (observed + float(distribution.ppf(q)) for q in (0.1, 0.9))
    settled = observed > line or remaining <= 0
    side = "Over" if over >= under else "Under"
    return {
        "player_id": player.canonical_id,
        "player_name": player.name,
        "team": player.team,
        "game_key": game.key,
        "matchup": f"{game.away} @ {game.home}",
        "state": game.state,
        "stat": stat,
        "line": line,
        "over": over,
        "under": under,
        "push": push,
        "side": side,
        "probability": max(over, under),
        "observed": observed,
        "projected": mean,
        "low": low,
        "high": high,
        "remaining_minutes": remaining,
        "eligible": not settled and prior["minutes"] >= 15 and not under_against_projection(side, mean, line),
        "confidence": "Amostra curta" if prior["season_games"] < 5 else "Experimental",
        "source": game.source,
        "line_source": "Referência estatística",
        **{
            key: prior[key]
            for key in ("season_mean", "recent_mean", "season_games", "history_games", "last_game")
        },
    }


def players_for_game(history: pd.DataFrame, game: LiveGame) -> list[LivePlayer]:
    if game.state == "live":
        return game.players
    if history.empty:
        return []
    before = history.loc[history["game_date"].lt(pd.Timestamp(game.day))]
    latest = before.sort_values("game_date").groupby("player_id").tail(1)
    latest = latest.loc[latest["team"].isin([game.home, game.away]) & latest["season"].eq(game.season)]
    return [
        LivePlayer(
            str(row["player_id"]),
            row["player_name"],
            row["team"],
            None,
            {},
            canonical_id=int(row["player_id"]),
        )
        for row in latest.to_dict("records")
    ]


def opportunity_candidates(
    history: pd.DataFrame, games: list[LiveGame], now: datetime | None = None
) -> list[dict]:
    if history.empty or not games:
        return []
    now = now or utc_now()
    results = []
    # Separa uma vez, mantendo a ordem original. Cada atleta consulta somente
    # o próprio histórico; os valores e o corte temporal do modelo são preservados.
    histories = {pid: group for pid, group in history.groupby("player_id", sort=False)}
    for game in games:
        if game.state not in {"pre", "live"}:
            continue
        if game.state == "pre":
            if not game.kickoff:
                continue
            kickoff = pd.to_datetime(game.kickoff, utc=True, errors="coerce")
            if pd.isna(kickoff) or kickoff.to_pydatetime() <= now:
                continue
        players = players_for_game(history, game)
        for player in players:
            if player.canonical_id is None:
                continue
            player_history = histories.get(player.canonical_id)
            if player_history is None:
                continue
            for stat in PROP_LABELS:
                prior = player_prior(player_history, player.canonical_id, game, stat)
                if prior is None or prior["season_mean"] < {"pts": 8, "reb": 2, "ast": 1}[stat]:
                    continue
                if prior["season_games"] < 3:
                    continue
                line = math.floor(prior["reference_mean"]) + 0.5
                row = _conditional_from_prior(prior, player, game, stat, line, now)
                if row is not None and row["eligible"]:
                    if prior["season_games"] < 5:
                        row["line_source"] = "Referência com histórico anterior"
                    results.append(row)
    return sorted(results, key=lambda row: (row["state"] == "live", row["probability"]), reverse=True)
