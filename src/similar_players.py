"""Jogadores estatisticamente semelhantes e como eles produziram contra um adversário.

Semelhança = distância euclidiana em z-scores do perfil da temporada: minutos, taxas por 36 minutos
e distribuição de arremessos por zona. Descreve estilo e papel; não garante comportamento futuro.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import numpy as np
import pandas as pd

RATE_STATS = ("pts", "reb", "ast", "fg3a", "fga", "fta", "stl", "blk", "tov")
ZONE_WEIGHT = 0.5  # as zonas, juntas, pesam metade do bloco de minutos + taxas por 36
MIN_GAMES, MIN_MINUTES = 10, 15.0


def player_vectors(
    history: pd.DataFrame, season: str, zone_frequency: pd.DataFrame | None = None, include: int | None = None
) -> pd.DataFrame:
    """Perfil por jogador na temporada (≥10 jogos e ≥15 min; `include` entra com ≥3 jogos)."""
    rows = history.loc[history["season"].eq(season)]
    grouped = rows.groupby("player_id")
    profile = grouped.agg(
        player_name=("player_name", "last"),
        team=("team", "last"),
        games=("minutes", "size"),
        minutes=("minutes", "mean"),
        pts=("pts", "mean"),
        reb=("reb", "mean"),
        ast=("ast", "mean"),
    )
    totals = grouped[["minutes", *RATE_STATS]].sum()
    for stat in RATE_STATS:
        profile[f"{stat}36"] = 36 * totals[stat] / totals["minutes"].where(totals["minutes"] > 0)
    keep = profile["games"].ge(MIN_GAMES) & profile["minutes"].ge(MIN_MINUTES)
    if include is not None and include in profile.index:
        keep |= (profile.index == include) & profile["games"].ge(3)
    profile = profile.loc[keep]
    if zone_frequency is not None and not zone_frequency.empty:
        profile = profile.join(zone_frequency.add_prefix("zone_"), how="left")
    return profile.dropna(subset=[f"{s}36" for s in RATE_STATS])


def similar_players(vectors: pd.DataFrame, player_id: int, n: int = 8) -> pd.DataFrame:
    """Os `n` mais próximos de `player_id`, com `similarity` = fração dos elegíveis mais distantes que ele."""
    if player_id not in vectors.index or len(vectors) < 3:
        return vectors.iloc[:0].assign(distance=[], similarity=[])
    features = ["minutes", *(f"{s}36" for s in RATE_STATS)]
    zones = [c for c in vectors if c.startswith("zone_")]
    data = vectors[features + zones].fillna(vectors[features + zones].mean())
    std = data.std(ddof=0).replace(0, 1)
    z = (data - data.mean()) / std
    if zones:
        z[zones] *= np.sqrt(ZONE_WEIGHT * len(features) / len(zones))
    distance = np.sqrt(((z - z.loc[player_id]) ** 2).sum(axis=1)).drop(player_id)
    others = len(distance)
    order = distance.sort_values()
    similarity = 1 - order.rank(method="min").sub(1) / max(others - 1, 1)
    result = vectors.loc[order.index[:n]].copy()
    result["distance"] = order.iloc[:n].to_numpy()
    result["similarity"] = similarity.iloc[:n].to_numpy()
    return result


def main_lines(predictions_path: str | Path, market: str) -> pd.DataFrame:
    """Linha mais cotada pelas casas por (dia, jogador) no mercado — lida sem alterar o arquivo."""
    columns = ["game_date", "player_id", "line"]
    path = Path(predictions_path)
    if not path.exists():
        return pd.DataFrame(columns=columns)
    with closing(sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)) as connection:
        quotes = pd.read_sql_query(
            "SELECT game_date, player_id, line FROM predictions "
            "WHERE market = ? AND player_id IS NOT NULL AND line IS NOT NULL AND line_source LIKE 'Casa:%'",
            connection,
            params=[market],
        )
    if quotes.empty:
        return pd.DataFrame(columns=columns)
    counts = quotes.value_counts(["game_date", "player_id", "line"]).rename("n").reset_index()
    # Empate entre linhas igualmente cotadas: a menor, para ser determinístico.
    counts = counts.sort_values(["game_date", "player_id", "n", "line"], ascending=[True, True, False, True])
    return counts.drop_duplicates(["game_date", "player_id"])[columns].reset_index(drop=True)


def versus_opponent(
    history: pd.DataFrame,
    similar: pd.DataFrame,
    opponent: str,
    market: str,
    season: str,
    lines: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Jogos dos semelhantes contra `opponent` na temporada: resultado, média própria e linha real."""
    columns = [
        "game_date", "player_id", "player_name", "team", "value", "season_mean", "diff_pct", "line", "side",
    ]  # fmt: skip
    current = history.loc[history["season"].eq(season) & history["player_id"].isin(list(similar.index))]
    rows = current.loc[current["opponent"].eq(opponent)]
    if rows.empty:
        return pd.DataFrame(columns=columns)
    means = current.groupby("player_id")[market].mean().rename("season_mean")
    out = rows[["game_date", "player_id", "player_name", "team", market]].rename(columns={market: "value"})
    out = out.join(means, on="player_id")
    out["diff_pct"] = out["value"] / out["season_mean"].where(out["season_mean"] > 0) - 1
    out["game_date"] = pd.to_datetime(out["game_date"]).dt.strftime("%Y-%m-%d")
    if lines is not None and not lines.empty:
        out = out.merge(lines, on=["game_date", "player_id"], how="left")
    else:
        out["line"] = np.nan
    side = np.where(out["value"] > out["line"], "Over", np.where(out["value"] < out["line"], "Under", "Push"))
    out["side"] = pd.Series(side, index=out.index).where(out["line"].notna())
    return out.sort_values("game_date", ascending=False)[columns].reset_index(drop=True)
