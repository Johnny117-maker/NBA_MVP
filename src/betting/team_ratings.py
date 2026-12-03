"""Eficiência por posse e forma dos times, a partir do box score dos jogadores.

Posses estimadas = FGA − OREB + TOV + 0,44 × FTA (fórmula usual do box score).
ORtg = pontos por 100 posses; DRtg = pontos sofridos por 100 posses do adversário;
Pace = média das posses dos dois times, ajustada para 48 minutos.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def team_game_table(player_history: pd.DataFrame) -> pd.DataFrame:
    """Uma linha por (game_id, team) com pontos, posses e os números do adversário."""
    columns = ["pts", "fga", "fta", "oreb", "tov", "minutes"]
    grouped = player_history.groupby(["game_id", "team"], as_index=False).agg(
        game_date=("game_date", "first"),
        season=("season", "first"),
        opponent=("opponent", "first"),
        is_home=("is_home", "first"),
        **{c: (c, "sum") for c in columns},
    )
    grouped["poss"] = grouped["fga"] - grouped["oreb"] + grouped["tov"] + 0.44 * grouped["fta"]
    opponent = grouped[["game_id", "team", "pts", "poss"]].rename(
        columns={"team": "opponent", "pts": "opp_pts", "poss": "opp_poss"}
    )
    table = grouped.merge(opponent, on=["game_id", "opponent"], how="inner")
    # Minutos de time = soma dos jogadores / 5 (48 sem prorrogação).
    team_minutes = (table["minutes"] / 5).clip(lower=48)
    table["pace"] = (table["poss"] + table["opp_poss"]) / 2 * 48 / team_minutes
    table["ortg"] = 100 * table["pts"] / table["poss"].replace(0, np.nan)
    table["drtg"] = 100 * table["opp_pts"] / table["opp_poss"].replace(0, np.nan)
    table["win"] = table["pts"] > table["opp_pts"]
    return table.sort_values(["game_date", "game_id"]).reset_index(drop=True)


def _record(rows: pd.DataFrame) -> str:
    wins = int(rows["win"].sum())
    return f"{wins}-{len(rows) - wins}"


def team_summary(table: pd.DataFrame, as_of: pd.Timestamp | None = None) -> pd.DataFrame:
    """Resumo da temporada mais recente de cada time, só com jogos antes de `as_of`."""
    if table.empty:
        return pd.DataFrame()
    data = table if as_of is None else table.loc[table["game_date"].lt(as_of)]
    if data.empty:
        return pd.DataFrame()
    season = data["season"].max()
    data = data.loc[data["season"].eq(season)]
    result = []
    for team, rows in data.groupby("team"):
        rows = rows.sort_values("game_date")
        last10 = rows.tail(10)
        poss, opp_poss = rows["poss"].sum(), rows["opp_poss"].sum()
        ortg = 100 * rows["pts"].sum() / poss
        drtg = 100 * rows["opp_pts"].sum() / opp_poss
        result.append(
            {
                "team": team,
                "season": season,
                "games": len(rows),
                "record": _record(rows),
                "last10": _record(last10),
                "home_record": _record(rows.loc[rows["is_home"].astype(bool)]),
                "away_record": _record(rows.loc[~rows["is_home"].astype(bool)]),
                "ortg": float(ortg),
                "drtg": float(drtg),
                "net": float(ortg - drtg),
                "net_last10": float(
                    100 * last10["pts"].sum() / last10["poss"].sum()
                    - 100 * last10["opp_pts"].sum() / last10["opp_poss"].sum()
                ),
                "pace": float(rows["pace"].mean()),
                "pts_per_game": float(rows["pts"].mean()),
                "opp_pts_per_game": float(rows["opp_pts"].mean()),
                "last_game_date": rows["game_date"].max().date().isoformat(),
                "form": [bool(w) for w in last10["win"]],
            }
        )
    return pd.DataFrame(result).sort_values("net", ascending=False).reset_index(drop=True)


def rest_days(table: pd.DataFrame, team: str, day: pd.Timestamp) -> int | None:
    """Dias desde o último jogo antes de `day` (1 = back-to-back)."""
    previous = table.loc[table["team"].eq(team) & table["game_date"].lt(day), "game_date"]
    if previous.empty:
        return None
    return int((day.normalize() - previous.max().normalize()).days)


def head_to_head(table: pd.DataFrame, team: str, opponent: str, limit: int = 5) -> list[dict]:
    rows = table.loc[table["team"].eq(team) & table["opponent"].eq(opponent)].tail(limit)
    return [
        {
            "date": r.game_date.date().isoformat(),
            "season": r.season,
            "home": bool(r.is_home),
            "pts": int(r.pts),
            "opp_pts": int(r.opp_pts),
            "win": bool(r.win),
        }
        for r in rows.itertuples(index=False)
    ]
