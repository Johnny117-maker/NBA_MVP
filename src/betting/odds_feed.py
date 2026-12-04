"""Coleta de odds reais na The Odds API (opcional, por chave) e normalização das cotações.

Nada aqui inventa preço: sem chave, sem resposta ou fora da cota local, a função levanta
`ProviderError` e a interface mostra "odd indisponível". As cotas locais por chave
(48 créditos/dia, 450/mês) ficam em `live_providers.FeedClient`.
"""

from __future__ import annotations

import pandas as pd

from ..daily_games import EASTERN
from ..entity_ids import normalized_name
from ..live_providers import FeedClient, ProviderError, team_code
from .markets import ODDS_API_TO_MARKET, PROP_MARKETS

BASE = "https://api.the-odds-api.com/v4/sports/basketball_nba"
GAME_MARKETS = {"h2h": "moneyline", "spreads": "spread", "totals": "total"}
# 1 crédito por mercado por jogo: só PTS, REB e AST para cobrir todos os jogos do dia no plano gratuito.
DEFAULT_PROP_MARKETS = ("pts", "reb", "ast")


def _et_day(commence_time: str) -> str:
    stamp = pd.to_datetime(commence_time, utc=True, errors="coerce")
    return "" if pd.isna(stamp) else stamp.tz_convert(EASTERN).date().isoformat()


def _game_key(event: dict) -> str:
    home, away = team_code(event.get("home_team")), team_code(event.get("away_team"))
    return f"{_et_day(event.get('commence_time', ''))}:{home}:{away}"


def _valid_price(outcome: dict) -> float | None:
    try:
        price = float(outcome.get("price"))  # type: ignore[arg-type]  # TypeError tratado abaixo
    except (TypeError, ValueError):
        return None
    return price if price > 1 else None


def parse_game_odds(payload: list[dict]) -> list[dict]:
    """Moneyline, spread e total de cada jogo, uma linha por casa e lado."""
    quotes = []
    for event in payload:
        key = _game_key(event)
        home, away = team_code(event.get("home_team")), team_code(event.get("away_team"))
        for book in event.get("bookmakers", []):
            for market in book.get("markets", []):
                name = GAME_MARKETS.get(market.get("key"))
                if name is None:
                    continue
                for outcome in market.get("outcomes", []):
                    price = _valid_price(outcome)
                    if price is None:
                        continue
                    if name == "total":
                        side, team = outcome.get("name"), home
                        if side not in {"Over", "Under"}:
                            continue
                    else:
                        team = team_code(outcome.get("name"))
                        if team not in {home, away}:
                            continue
                        side = "win" if name == "moneyline" else "cover"
                    line = outcome.get("point")
                    quotes.append(
                        {
                            "game_key": key,
                            "kind": "game",
                            "market": name,
                            "team": team,
                            "side": side,
                            "line": float(line) if line is not None else None,
                            "odds": price,
                            "bookmaker": book.get("title", book.get("key", "")),
                            "updated_at": market.get("last_update") or book.get("last_update"),
                            "selection_key": f"{name}|{team if name != 'total' else side}",
                        }
                    )
    return quotes


def parse_prop_odds(payload: dict) -> list[dict]:
    key = _game_key(payload)
    quotes = []
    for book in payload.get("bookmakers", []):
        for market in book.get("markets", []):
            name = ODDS_API_TO_MARKET.get(market.get("key"))
            if name is None:
                continue
            for outcome in market.get("outcomes", []):
                price, side = _valid_price(outcome), outcome.get("name")
                line = outcome.get("point")
                if price is None or side not in {"Over", "Under"} or line is None:
                    continue
                player = outcome.get("description", "")
                quotes.append(
                    {
                        "game_key": key,
                        "kind": "player",
                        "market": name,
                        "player_name": player,
                        "name_key": normalized_name(player),
                        "side": side,
                        "line": float(line),
                        "odds": price,
                        "bookmaker": book.get("title", book.get("key", "")),
                        "updated_at": market.get("last_update") or book.get("last_update"),
                        "selection_key": f"{normalized_name(player)}|{name}|{side}",
                    }
                )
    return quotes


def fetch_game_odds(client: FeedClient) -> list[dict]:
    if not client.keys.odds:
        raise ProviderError("The Odds API: chave não configurada (NBA_ODDS_API_KEY).")
    payload = client.get(
        "The Odds API",
        BASE + "/odds",
        params={
            "apiKey": client.keys.odds,
            "regions": "us",
            "oddsFormat": "decimal",
            "markets": ",".join(GAME_MARKETS),
        },
        cost=len(GAME_MARKETS),
        ttl=600,
    )
    return parse_game_odds(payload)


def fetch_prop_odds(
    client: FeedClient, game_key: str, markets: tuple[str, ...] = DEFAULT_PROP_MARKETS
) -> list[dict]:
    if not client.keys.odds:
        raise ProviderError("The Odds API: chave não configurada (NBA_ODDS_API_KEY).")
    unknown = set(markets) - set(PROP_MARKETS)
    if unknown:
        raise ValueError(f"Mercados desconhecidos: {sorted(unknown)}")
    events = client.get("The Odds API", BASE + "/events", params={"apiKey": client.keys.odds}, ttl=3600)
    event = next((item for item in events if _game_key(item) == game_key), None)
    if event is None:
        raise ProviderError("The Odds API: confronto não encontrado.")
    payload = client.get(
        "The Odds API",
        f"{BASE}/events/{event['id']}/odds",
        params={
            "apiKey": client.keys.odds,
            "regions": "us",
            "oddsFormat": "decimal",
            "markets": ",".join(PROP_MARKETS[m].odds_api_key for m in markets),
        },
        cost=len(markets),
        ttl=600,
    )
    return parse_prop_odds(payload)
