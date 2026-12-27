"""Comparativo: as automáticas ao lado do que ferramentas gratuitas publicam sobre os próprios palpites.

Só leitura e sem conta. Nada daqui entra na projeção, nas indicações nem no Bet Tracker.
- PropLab (MCP): cerca de 10 props por dia, 1 unidade na odd de DraftKings ou FanDuel. O MCP pede conta para
  o quadro; o JSON público do site, liberado no robots.txt deles, traz o mesmo registro.
- LazyEdge (plugin e MCP): todos os props de pontos, rebotes e assistências na linha principal, ao preço dos
  mercados de previsão (Kalshi e Polymarket), sem descontar a taxa deles.
Conferido em 2026-12-27 com os box scores do banco: 72 de 72 resultados do PropLab e 465 de 465 jogos do
LazyEdge batem.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import requests

from ..live_providers import FeedClient, ProviderError
from ..live_store import get_state, set_state
from . import service, tracker
from .markets import PROP_MARKETS
from .odds_feed import _decimal

PROPLAB_URL = "https://nbaproplab.com/api/v1"
LAZYEDGE_URL = "https://api.lazyedge.net/v1/mcp"
AGENT = {"User-Agent": "mcp-client/1.0"}
CACHE_SECONDS = 1800
LAZYEDGE_STATE = "external:lazyedge"
LAZYEDGE_DAYS_PER_VISIT = 25  # sem chave, eles aceitam 30 consultas por minuto
GRADING_DAYS = 2  # depois disso a nota do dia não muda mais: sem resultado, ele não teve palpite
FORMAT_ERRORS = (KeyError, IndexError, TypeError, ValueError)

PROPLAB_MARKETS = {
    "Points": "pts", "Rebounds": "reb", "Assists": "ast", "Threes": "fg3m", "Steals": "stl", "Blocks": "blk",
    "PtsReb": "pr", "PtsAst": "pa", "RebAst": "ra", "PtsRebAst": "pra",
}  # fmt: skip
PROPLAB_STATUS = {
    "pending": "pendente", "hit": "ganha", "miss": "perdida", "void": "anulada", "push": "devolvida",
}  # fmt: skip


def _day(day: str, settled: int, wins: int, staked: float, profit: float) -> dict:
    return {"date": day, "settled": settled, "wins": wins, "staked": staked, "profit": profit}


def our_days(tracker_path: str | Path) -> list[dict]:
    """Automáticas por dia de jogo; dia com aposta pendente ainda não conta."""
    days = []
    for day, rows in tracker.list_bets(tracker_path, tracker.AUTO_KIND).groupby("game_date"):
        if not rows["status"].eq("pendente").any():
            total = tracker._group_metrics(rows)
            days.append(_day(str(day), total["settled"], total["wins"], total["staked"], total["profit"]))
    return days


def proplab_days(client: FeedClient, first: str) -> list[dict]:
    record = client.get(
        "PropLab",
        f"{PROPLAB_URL}/track-record",
        params={"league": "nba", "from": first},
        headers=AGENT,
        ttl=CACHE_SECONDS,
    )
    # shortcut: palpite sem odd publicada conta como apostado (38 de 739 na temporada, nenhum desde 28/11);
    # trocar se eles passarem a publicar quantos do dia têm odd.
    return [
        _day(r["date"], r["picksSettled"], r["hits"], r["picksSettled"], r["profit"])
        for r in sorted(record["dailyResults"], key=lambda r: r["date"])
    ]


def proplab_today(client: FeedClient, today: str) -> list[dict]:
    board = client.get("PropLab", f"{PROPLAB_URL}/seo/board", headers=AGENT, ttl=CACHE_SECONDS)
    if board["slateDate"] != today:
        return []
    return [
        {
            "selection": p["playerName"],
            "matchup": f"{p['teamAbbr']} x {p['opponentAbbr']}",
            "market": PROP_MARKETS[PROPLAB_MARKETS[p["statType"]]].label
            if p["statType"] in PROPLAB_MARKETS
            else p["statType"],
            "side": p["direction"],
            "line": p["line"],
            "odds": _decimal(str(p.get("odds") or "")),
            "status": PROPLAB_STATUS.get(p["outcome"], p["outcome"]),
        }
        for p in board["picks"]
    ]


def _lazyedge_day(day: str, closed: bool) -> dict | None:
    """Resultado publicado do dia: palpites, acertos e preço médio pago. None = sem palpite ou, no dia recente
    (`closed` falso), ainda com jogo sem nota."""
    call: dict[str, Any] = {"name": "results", "arguments": {"sport": "nba", "date": day}}
    reply = requests.post(
        LAZYEDGE_URL,
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": call},
        headers={**AGENT, "Accept": "application/json, text/event-stream"},
        timeout=(3, 12),
    )
    reply.raise_for_status()
    totals = json.loads(reply.json()["result"]["content"][0]["text"])["totals"]
    props = totals["props_main"]
    if not props or (not closed and totals["graded"] < totals["games"]):
        return None
    return {"settled": props["n"], "wins": props["won"], "price": props["avg_price"]}


def lazyedge_days(db_path: str | Path, first: str, today: date) -> tuple[list[dict], str | None]:
    """Uma consulta por dia, do mais novo ao mais antigo. O dia com nota fica guardado; a temporada completa
    entra aos poucos, `LAZYEDGE_DAYS_PER_VISIT` por abertura da página."""
    saved = get_state(db_path, LAZYEDGE_STATE, {})
    past = [
        (today - timedelta(n)).isoformat() for n in range(1, (today - date.fromisoformat(first)).days + 1)
    ]
    missing = [day for day in past if day not in saved][:LAZYEDGE_DAYS_PER_VISIT]
    closed_before = (today - timedelta(GRADING_DAYS)).isoformat()

    def fetch(day: str) -> tuple[str, dict | None, bool]:
        try:
            return day, _lazyedge_day(day, day < closed_before), True
        except (requests.RequestException, *FORMAT_ERRORS):
            return day, None, False

    with ThreadPoolExecutor(5) as pool:
        fetched = list(pool.map(fetch, missing))
    new = {day: value for day, value, ok in fetched if ok and (value or day < closed_before)}
    if new:
        saved = {**get_state(db_path, LAZYEDGE_STATE, {}), **new}
        set_state(db_path, LAZYEDGE_STATE, saved)
    failed = [day for day, _, ok in fetched if not ok]
    days = [
        # Mesmo número de contratos em cada palpite, com 1 unidade em média: rende acertos ÷ preço − palpites.
        _day(day, r["settled"], r["wins"], r["settled"], r["wins"] / r["price"] - r["settled"])
        for day, r in sorted(saved.items())
        if r and day >= first
    ]
    return days, f"sem resposta para {len(failed)} dia(s), o mais recente {max(failed)}" if failed else None


def summary(days: list[dict]) -> dict:
    settled, staked = sum(d["settled"] for d in days), sum(d["staked"] for d in days)
    wins, profit = sum(d["wins"] for d in days), sum(d["profit"] for d in days)
    return {
        "days": len(days),
        "since": min((d["date"] for d in days), default=None),
        "settled": settled,
        "wins": wins,
        "win_rate": wins / settled if settled else None,
        "profit": profit,
        "roi": profit / staked if staked else None,
    }


def comparison(db_path: str | Path, tracker_path: str | Path, today: date) -> dict:
    """Cada fonte nos dias em que as automáticas já fecharam e na temporada inteira. Uma fonte fora do ar
    vira aviso e não derruba as outras."""
    ours = our_days(tracker_path)
    common = {d["date"] for d in ours}
    history = service.load_context(db_path)["history"]
    season = history.loc[history["season"].eq(history["season"].max())] if not history.empty else history
    first = season["game_date"].min().date().isoformat() if not season.empty else today.isoformat()
    client = FeedClient(db_path)

    sources: list[dict[str, Any]] = [
        {"key": "nosso", "name": "Nossas automáticas", "url": None, "error": None, "daily": ours}
    ]
    picks: list[dict] = []
    proplab: dict[str, Any] = {
        "key": "proplab",
        "name": "PropLab",
        "url": "https://nbaproplab.com/track-record",
    }
    try:
        proplab |= {"daily": proplab_days(client, first), "error": None}
        picks = proplab_today(client, today.isoformat())
    except ProviderError as error:
        proplab = {"daily": [], **proplab, "error": str(error)}
    except FORMAT_ERRORS:
        proplab = {"daily": [], **proplab, "error": "o formato da resposta mudou"}
    daily, failure = lazyedge_days(db_path, first, today)
    lazyedge = {"key": "lazyedge", "name": "LazyEdge", "url": "https://lazyedge.net/results/nba"}
    sources += [proplab, {**lazyedge, "daily": daily, "error": failure}]

    for source in sources:
        source["same_days"] = summary([d for d in source["daily"] if d["date"] in common])
        source["season"] = summary(source["daily"])
    curve = [
        {"date": day}
        | {
            s["key"]: summary([d for d in s["daily"] if d["date"] in common and d["date"] <= day])["roi"]
            for s in sources
        }
        for day in sorted(common)
    ]
    today_bets = tracker.list_bets(tracker_path, tracker.AUTO_KIND, today, today)
    ours_today = [
        {key: bet[key] for key in ("selection", "matchup", "side", "line", "odds", "status")}
        | {"market": PROP_MARKETS[bet["market"]].label if bet["market"] in PROP_MARKETS else bet["market"]}
        for bet in today_bets.to_dict("records")
    ]
    return {
        "sources": sources,
        "curve": curve,
        "today": [
            {"key": "nosso", "name": "Nossas automáticas", "picks": ours_today},
            {"key": "proplab", "name": "PropLab", "picks": picks},
        ],
    }
