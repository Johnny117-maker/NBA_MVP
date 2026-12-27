"""Painel Props: últimos 10 jogos contra a linha da casa e o que o adversário cede em cada mercado.

Descreve jogos passados, não o próximo: medido em 2026-12-26, a taxa dos últimos 10 não teve relação com o
resultado seguinte (correlação 0,004). Por isso não entra na projeção nem nas indicações do dia.
"""

from __future__ import annotations

import pandas as pd

from .grading import OUT_STATUSES
from .markets import PROP_MARKETS

RECENT_GAMES = 10
MIN_HIGHLIGHT_GAMES = 5
MAX_HIGHLIGHTS = 10


def main_quote(quotes: list[dict]) -> dict:
    """Linha principal: preço justo mais perto de 50% (não a de maior EV, que lidera o quadro)."""
    return min(
        quotes, key=lambda q: (abs((q["fair_probability"] or q["implied_probability"]) - 0.5), q["line"])
    )


def allowed_by_team(history: pd.DataFrame, market: str) -> dict[str, dict]:
    """O que cada time cede por jogo no mercado, na temporada atual. `rank` 1 = cede mais."""
    if history.empty:
        return {}
    season = history.loc[history["season"].eq(history["season"].max())]
    games = season.groupby(["game_date", "game_id", "opponent"])[market].sum()  # em ordem de data
    by_team = games.groupby(level="opponent")
    table = pd.DataFrame({"allowed": by_team.mean()})
    table["last10"] = games.groupby(level="opponent").tail(RECENT_GAMES).groupby(level="opponent").mean()
    table["rank"] = table["allowed"].rank(ascending=False, method="min").astype(int)
    table["vs_league"] = table["allowed"] / table["allowed"].mean() - 1
    return {str(team): row for team, row in table.to_dict("index").items()}


def panel_rows(cards: list[dict], history: pd.DataFrame) -> list[dict]:
    """Uma linha por jogador e mercado cotado hoje, na linha principal. Empate com a linha não conta."""
    groups: dict[tuple[int, str], list[dict]] = {}
    for card in cards:
        if card["bet_type"] == "player" and card["type"] == "priced":
            groups.setdefault((card["player_id"], card["market"]), []).append(card)
    defenses = {market: allowed_by_team(history, market) for market in {m for _, m in groups}}
    rows = []
    for (player_id, market), quotes in groups.items():
        main = main_quote(quotes)
        line = main["line"]
        values = [g["value"] for g in main["profile"]["recent"]][-RECENT_GAMES:]
        rows.append(
            {
                "player_id": player_id,
                "player_name": main["selection"],
                "team": main["team"],
                "matchup": main["matchup"],
                "opponent": main["opponent"],
                "injury_status": main["injury_status"],
                "market": market,
                "market_label": main["market_label"],
                "line": line,
                "sides": {
                    q["side"]: {
                        "odds": q["odds"],
                        "bookmaker": q["bookmaker"],
                        "hit_probability": q["hit_probability"],
                    }
                    for q in quotes
                    if q["line"] == line
                },
                "values": values,
                "mean": sum(values) / len(values) if values else None,
                "over": sum(v > line for v in values),
                "under": sum(v < line for v in values),
                "defense": defenses[market].get(main["opponent"]),
            }
        )
    return sorted(rows, key=lambda r: list(PROP_MARKETS).index(r["market"]))


def highlights(rows: list[dict], side: str) -> list[dict]:
    """Maiores taxas do lado nos últimos 10 jogos, entre quem joga, tem odd e 5 jogos ou mais."""
    key = side.lower()
    ranked = [
        r
        for r in rows
        if side in r["sides"]
        and r["over"] + r["under"] >= MIN_HIGHLIGHT_GAMES
        and r["injury_status"] not in OUT_STATUSES
    ]
    ranked.sort(
        key=lambda r: (-r[key] / (r["over"] + r["under"]), -(r["over"] + r["under"]), r["player_name"])
    )
    return ranked[:MAX_HIGHLIGHTS]
