"""Coleta de odds reais na The Odds API e na SportsGameOdds (opcionais, por chave) e normalização.

Nada aqui inventa preço: sem chave, sem resposta ou fora da cota local, a função levanta
`ProviderError` e a interface mostra "odd indisponível". As cotas locais por chave ficam em
`live_providers.FeedClient`.
"""

from __future__ import annotations

from collections.abc import Collection

import pandas as pd

from ..daily_games import EASTERN
from ..entity_ids import normalized_name
from ..live_providers import FeedClient, ProviderError, team_code
from ..live_types import utc_now
from .markets import ODDS_API_TO_MARKET, PROP_MARKETS

BASE = "https://api.the-odds-api.com/v4/sports/basketball_nba"
GAME_MARKETS = {"h2h": "moneyline", "spreads": "spread", "totals": "total"}
# 1 crédito por mercado por jogo: só PTS, REB e AST para cobrir todos os jogos do dia no plano gratuito.
DEFAULT_PROP_MARKETS = ("pts", "reb", "ast")

SGO_EVENTS = "https://api.sportsgameodds.com/v2/events"
# Mercados que só a SportsGameOdds traz: lá o custo é por jogo devolvido, não por mercado. Sem histórico
# contra linhas reais, ficam fora das indicações e dos registros automáticos; as previsões são gravadas.
SGO_STATS = {
    "pra": "points+rebounds+assists",
    "stl": "steals",
    "blk": "blocks",
    "fg3m": "threePointersMade",
}
# Reserva (decisão do dono, 2026-12-27): só nos jogos em que a The Odds API falhou, em geral por crédito.
SGO_RESERVE_STATS = {"pts": "points", "reb": "rebounds", "ast": "assists"}
# Várias linhas por jogador só da Bovada, como a The Odds API entrega: 29 das 30 primeiras indicações
# saíram delas. Com as de todas as casas, os registros do dia se multiplicariam.
SGO_ALT_BOOK = "bovada"
SGO_BOOKS = {
    "draftkings": "DraftKings",
    "fanduel": "FanDuel",
    "betmgm": "BetMGM",
    "caesars": "Caesars",
    "espnbet": "ESPN Bet",
    "bovada": "Bovada",
    "pointsbet": "PointsBet",
    "unibet": "Unibet",
    "williamhill": "William Hill",
}
# shortcut: nomes vistos diferentes dos nossos em 26/12/2026; acrescentar quando faltar a linha de alguém.
SGO_NAMES = {"Alexandre Sarr": "Alex Sarr", "Kevin Porter": "Kevin Porter Jr."}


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


def _decimal(american: str | None) -> float | None:
    """Odd americana para decimal: -110 → 1,91. Válida só com módulo de 100 ou mais."""
    try:
        value = float(american or "")
    except ValueError:
        return None
    if not abs(value) >= 100:
        return None
    price = round(1 + (value / 100 if value > 0 else 100 / -value), 2)
    return price if price > 1 else None


def parse_sgo_props(payload: dict, seen_at: str) -> list[dict]:
    """Over e Under por casa. `seen_at`: hora da consulta (a API não define o que a dela significa)."""
    quotes = []
    for event in payload["data"]:
        teams = {side: event["teams"][side]["names"]["long"] for side in ("home", "away")}
        key = _game_key(
            {
                "home_team": teams["home"],
                "away_team": teams["away"],
                "commence_time": event["status"]["startsAt"],
            }
        )
        odds = event.get("odds") or {}
        for player_id, info in (event.get("players") or {}).items():
            player = SGO_NAMES.get(info["name"], info["name"])
            for market, stat in (SGO_STATS | SGO_RESERVE_STATS).items():
                for side in ("Over", "Under"):
                    quoted = odds.get(f"{stat}-{player_id}-game-ou-{side.lower()}") or {}
                    for book, main in (quoted.get("byBookmaker") or {}).items():
                        if book not in SGO_BOOKS:
                            continue
                        several = book == SGO_ALT_BOOK and market in SGO_RESERVE_STATS
                        for offer in [main, *((main.get("altLines") or []) if several else [])]:
                            price, line = _decimal(offer.get("odds")), offer.get("overUnder")
                            if price is None or line is None or not offer.get("available"):
                                continue
                            quotes.append(
                                {
                                    "source": "SportsGameOdds",
                                    "game_key": key,
                                    "kind": "player",
                                    "market": market,
                                    "player_name": player,
                                    "name_key": normalized_name(player),
                                    "side": side,
                                    "line": float(line),
                                    "odds": price,
                                    "bookmaker": SGO_BOOKS[book],
                                    "updated_at": seen_at,
                                    "selection_key": f"{normalized_name(player)}|{market}|{side}",
                                }
                            )
    return quotes


def fetch_sgo_props(client: FeedClient, games: list[dict], uncovered: Collection[str] = ()) -> list[dict]:
    """Cestas de 3, PRA, roubos e tocos de todos os jogos abertos do dia, numa consulta só.

    `uncovered`: `game_key` dos jogos sem resposta da The Odds API; neles vêm também PTS, REB e AST.
    """
    stats = SGO_STATS | (SGO_RESERVE_STATS if uncovered else {})
    last = max(pd.to_datetime(g["tipoff"], utc=True) for g in games)
    payload = client.get(
        "SportsGameOdds",
        SGO_EVENTS,
        headers={"X-Api-Key": client.keys.sportsgameodds},
        params={
            "leagueID": "NBA",
            "oddsAvailable": "true",
            "started": "false",
            "startsBefore": (last + pd.Timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "includeOpposingOdds": "true",
            "limit": str(len(games)),  # cada jogo devolvido gasta 1 do limite mensal
            "oddIDs": ",".join(f"{stat}-PLAYER_ID-game-ou-over" for stat in stats.values()),
        }
        | ({"includeAltLines": "true"} if uncovered else {}),
        cost=len(games),
        ttl=600,
    )
    try:
        quotes = parse_sgo_props(payload, utc_now().isoformat())
    except (AttributeError, KeyError, TypeError, ValueError):
        raise ProviderError("SportsGameOdds: resposta em formato inesperado.") from None
    keys = {g["game_key"] for g in games}
    return [q for q in quotes if q["game_key"] in (keys if q["market"] in SGO_STATS else uncovered)]
