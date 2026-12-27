"""Repete, só com dias novos, os cortes de palpites fixados em 27/12/2026. Somente leitura.

Uso: python scripts/recheck_picks.py [--since 2026-12-27] [--until 2027-01-10]

Os cortes e o retorno anterior de cada um ficaram escritos antes de existir resultado novo: um grupo só
"se repete" se mantiver o sinal nos dias novos. Não acrescente corte depois de olhar os resultados.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.app_paths import data_path  # noqa: E402
from src.betting.service import PROP_OVERROUND  # noqa: E402
from src.entity_ids import normalized_name  # noqa: E402
from src.ml.features import _report_name  # noqa: E402

FIRST_NEW_DAY = "2026-12-27"  # até 26/12 os resultados já tinham sido vistos quando os cortes foram fixados
MIN_DAYS = 10
MIN_GAMES = 8  # jogos anteriores para o perfil do jogador
STATS = ["pts", "reb", "ast"]


def read(path: Path, sql: str, params: tuple = ()) -> pd.DataFrame:
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as connection:
        return pd.read_sql_query(sql, connection, params=params)


def recorded_bets(tracker: Path, since: str, until: str) -> pd.DataFrame:
    """Automáticas liquidadas, como o app gravou."""
    bets = read(
        tracker,
        "SELECT origin, game_date, game_key, bet_type, market, side, odds, probability, "
        "status='ganha' AS won, profit / stake AS profit FROM bets WHERE origin IN ('auto','auto_todas') "
        "AND status IN ('ganha','perdida') AND odds IS NOT NULL AND game_date BETWEEN ? AND ?",
        (since, until),
    )
    return bets.assign(above=bets["probability"] * bets["odds"] > 1)


def main_lines(predictions: Path, since: str, until: str) -> tuple[pd.DataFrame, pd.Series]:
    """Primeira cotação pré-jogo da linha principal (a mais perto de 50%) por jogador, mercado e lado, e o
    handicap absoluto de cada jogo."""
    rows = read(
        predictions,
        "SELECT p.created_at, p.tipoff, p.game_date, p.game_key, p.bet_type, p.player_id, p.team, "
        "p.opponent, p.market, p.side, p.line, p.odds, r.outcome, "
        "json_extract(p.features,'$.fair_probability') AS fair "
        "FROM predictions p JOIN prediction_results r ON r.prediction_id=p.id "
        "WHERE p.odds IS NOT NULL AND r.outcome IN ('WIN','LOSS') AND p.game_date BETWEEN ? AND ? "
        # Mercados da SportsGameOdds entraram depois de os cortes serem fixados.
        "AND (p.bet_type='game' OR p.market IN ('pts','reb','ast'))",
        (since, until),
    )
    rows["quoted"] = pd.to_datetime(rows["created_at"], utc=True)
    rows = rows.loc[rows["quoted"] <= pd.to_datetime(rows["tipoff"], utc=True, format="ISO8601")]
    rows = rows.sort_values("quoted", kind="stable")
    spreads = rows.loc[rows["market"].eq("spread")].assign(gap=lambda f: (f["odds"] - 1.9).abs())
    spread = spreads.sort_values(["quoted", "gap"]).groupby("game_key")["line"].first().abs()
    lines = rows.loc[rows["bet_type"].eq("player")].astype({"player_id": "int64"})
    lines = lines.drop_duplicates(["game_key", "player_id", "market", "side", "line"])
    lines["fair"] = lines["fair"].astype(float).fillna(1 / lines["odds"] / PROP_OVERROUND)
    lines["won"] = lines["outcome"].eq("WIN")
    lines["profit"] = np.where(lines["won"], lines["odds"] - 1, -1.0)
    lines["gap"] = (lines["fair"] - 0.5).abs()
    lines = lines.sort_values("gap", kind="stable")
    return lines.drop_duplicates(["game_key", "player_id", "market", "side"]).reset_index(drop=True), spread


def add_context(lines: pd.DataFrame, box: pd.DataFrame, report: pd.DataFrame) -> pd.DataFrame:
    """Perfil do jogador, defesa e ritmo só com jogos anteriores ao dia; desfalques só do boletim publicado
    antes da cotação."""
    box = box.loc[box["minutes"].gt(0)].sort_values("game_date", kind="stable")
    box = box.assign(name=box["player_name"].map(normalized_name))
    report = report.loc[report["player"].notna()].copy()
    report["at"] = pd.to_datetime(report["report_datetime"])
    report["day"] = pd.to_datetime(report["game_date"]).dt.strftime("%Y-%m-%d")
    report["name"] = report["player"].map(_report_name)
    parts = []
    for day, today in lines.groupby("game_date"):
        past = box.loc[box["game_date"] < day]
        players = past.groupby("player_id").agg(
            games=("pts", "size"),
            minutes=("minutes", "mean"),
            ppg=("pts", "mean"),
            team=("team", "last"),
            name=("name", "last"),
        )
        players = players.loc[players["games"] >= MIN_GAMES]
        players["scorer_rank"] = players.groupby("team")["ppg"].rank(ascending=False)
        today = today.join(players[["minutes", "ppg", "scorer_rank"]], on="player_id")

        sums = past.groupby(["game_id", "game_date", "team", "opponent"], as_index=False)[
            [*STATS, "fga", "fta", "tov", "oreb"]
        ].sum()
        sums = sums.sort_values("game_date", kind="stable")
        sums["poss"] = sums["fga"] + 0.44 * sums["fta"] + sums["tov"] - sums["oreb"]
        allowed = sums.groupby("opponent").tail(15).groupby("opponent")[STATS].mean().rank(ascending=False)
        pace = sums.groupby("team").tail(15).groupby("team")["poss"].mean()
        rank = pd.Series(np.nan, index=today.index)
        for stat in STATS:
            rank = rank.where(today["market"].ne(stat), today["opponent"].map(allowed[stat]))
        today["defense_rank"] = rank  # 1 = quem mais cede
        today["fast"] = (today["team"].map(pace) + today["opponent"].map(pace)) / 2 > pace.mean()

        history = {pid: g for pid, g in past.groupby("player_id")}
        today["last10"] = [
            (history[r.player_id][r.market].tail(10) > r.line).mean()
            if len(history.get(r.player_id, ())) >= MIN_GAMES
            else np.nan
            for r in today.itertuples()
        ]

        published = report.loc[report["day"].eq(day)].sort_values("at", kind="stable")
        starters = players.loc[players["minutes"] >= 28]
        today["starter_out"] = False
        for quoted, group in today.groupby("quoted"):
            eastern = quoted.tz_convert("America/New_York").tz_localize(None)
            latest = published.loc[published["at"] < eastern].drop_duplicates("name", keep="last")
            out = starters.loc[starters["name"].isin(latest.loc[latest["status"].eq("Out"), "name"])]
            absent = {team: set(g.index) for team, g in out.groupby("team")}
            today.loc[group.index, "starter_out"] = [
                bool(absent.get(r.team, set()) - {r.player_id}) for r in group.itertuples()
            ]
        parts.append(today)
    return pd.concat(parts)


def interval(rows: pd.DataFrame, value: str) -> tuple[float, float]:
    """IC de 95% da média, reamostrando jogos inteiros (palpites do mesmo jogo andam juntos)."""
    games = rows.groupby("game_key")[value].agg(["sum", "size"]).to_numpy(dtype=float)
    drawn = games[np.random.default_rng(7).integers(0, len(games), (4000, len(games)))].sum(axis=1)
    low, high = np.quantile(drawn[:, 0] / drawn[:, 1], [0.025, 0.975])
    return float(low), float(high)


def summarize(name: str, before: float, rows: pd.DataFrame) -> dict:
    result: dict = {"corte": name, "antes": f"{before:+.1%}", "n": len(rows)}
    if rows.empty:
        return result
    games = rows["game_key"].nunique()
    low, high = interval(rows, "profit")
    return result | {
        "jogos": games,
        "acerto": f"{rows['won'].mean():.1%}",
        "empate": f"{(1 / rows['odds']).mean():.1%}",
        "lucro": f"{rows['profit'].sum():+.2f}",
        "retorno": f"{rows['profit'].mean():+.1%}",
        "IC 95%": f"{low:+.1%} a {high:+.1%}" if games >= 5 else "poucos jogos",
    }


def recorded_cuts(bets: pd.DataFrame) -> list[dict]:
    every = bets.loc[bets["origin"].eq("auto_todas") & bets["bet_type"].eq("player")]
    under = every["side"].eq("Under")
    return [
        summarize("Indicações do dia", 0.059, bets.loc[bets["origin"].eq("auto")]),
        summarize("Todos: acima do empate", 0.062, every.loc[every["above"]]),
        summarize("Todos: abaixo do empate", -0.075, every.loc[~every["above"]]),
        summarize("Todos: Under", -0.003, every.loc[under]),
        summarize("Todos: Over", -0.107, every.loc[~under]),
        summarize(
            "Under de pontos acima do empate",
            0.201,
            every.loc[under & every["above"] & every["market"].eq("pts")],
        ),
    ]


def matchup_cuts(lines: pd.DataFrame, spread: pd.Series) -> list[dict]:
    over, under = lines["side"].eq("Over"), lines["side"].eq("Under")
    star, hot = lines["scorer_rank"] <= 2, lines["last10"]
    slow_strong = under & lines["defense_rank"].ge(21) & ~lines["fast"]
    blowout = lines["game_key"].map(spread) >= 8
    return [
        summarize("Over dos 2 maiores pontuadores", -0.128, lines.loc[over & star]),
        summarize("Over de quem faz 25+ pontos", -0.158, lines.loc[over & lines["ppg"].ge(25)]),
        summarize("Over de quem bateu 70%+ dos últimos 10", -0.141, lines.loc[over & hot.ge(0.7)]),
        summarize("Over de destaque que bateu 60%+", -0.086, lines.loc[over & star & hot.ge(0.6)]),
        summarize(
            "Over de destaque com titular fora",
            -0.117,
            lines.loc[over & star & lines["starter_out"]],
        ),
        summarize(
            "Over contra defesa fraca, jogo rápido",
            -0.123,
            lines.loc[over & lines["defense_rank"].le(10) & lines["fast"]],
        ),
        summarize("Under contra defesa forte, jogo lento", 0.024, lines.loc[slow_strong]),
        summarize("  só pontos", 0.095, lines.loc[slow_strong & lines["market"].eq("pts")]),
        summarize(
            "Under de titular, favorito por 8+", -0.020, lines.loc[under & lines["minutes"].ge(28) & blowout]
        ),
    ]


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--since", default=FIRST_NEW_DAY)
    parser.add_argument("--until", default="9999-12-31")
    parser.add_argument("--data", type=Path, default=data_path("nba.db").parent, help="pasta dos bancos")
    args = parser.parse_args()

    bets = recorded_bets(args.data / "bet_tracker.sqlite", args.since, args.until)
    days = bets["game_date"].nunique()
    print(f"Dias conferidos desde {args.since}: {days} de {MIN_DAYS}")
    if not days:
        return
    if days < MIN_DAYS:
        print("Ainda é cedo: use só para acompanhar, não para mudar regra.")
    print("\nO que o app gravou")
    print(pd.DataFrame(recorded_cuts(bets)).fillna("").to_string(index=False))

    lines, spread = main_lines(args.data / "predictions.sqlite", args.since, args.until)
    if lines.empty:
        return
    box = read(
        args.data / "nba.db",
        "SELECT game_id, substr(game_date,1,10) AS game_date, player_id, player_name, team, opponent, "
        "minutes, pts, reb, ast, fga, fta, tov, oreb FROM player_game_stats",
    )
    report = read(args.data / "nba_sync.sqlite", "SELECT * FROM official_injury_report")
    lines = add_context(lines, box, report)
    print("\nEstrelas e confrontos (linha principal, primeira cotação do dia)")
    print(pd.DataFrame(matchup_cuts(lines, spread)).fillna("").to_string(index=False))
    print("\nSão 15 cortes: por puro acaso, cerca de um deles sai com o IC fora do zero.")


if __name__ == "__main__":
    main()
