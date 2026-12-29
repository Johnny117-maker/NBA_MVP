"""Comparativo e telas do PropLab e do LazyEdge: o que as duas publicam sobre os próprios palpites.

Só leitura e sem conta. Nada daqui entra na projeção, nas indicações nem no Bet Tracker.
- PropLab (MCP): cerca de 10 props por dia, 1 unidade na odd de DraftKings ou FanDuel. O MCP pede conta para
  o quadro; o JSON público do site, liberado no robots.txt deles, traz o mesmo registro.
- LazyEdge (plugin e MCP): todos os props de pontos, rebotes e assistências na linha principal, ao preço dos
  mercados de previsão (Kalshi e Polymarket), sem descontar a taxa deles.
Conferido em 2026-12-27 com os box scores do banco: 72 de 72 resultados do PropLab e 465 de 465 jogos do
LazyEdge batem.

Palpite por palpite, só o que elas abrem de graça fica guardado, dia a dia: do PropLab, o quadro do dia e o
anterior, mais os Premium recentes; do LazyEdge, os props do jogo grátis do dia, os palpites de vencedor,
spread e total de todos os jogos e, a partir do dia seguinte, os props de todos os jogos desde 16/11/2026
(arquivos públicos de lazyedge.net/proof, fechados minutos antes de cada jogo). De 21/10 a 15/11 os props só
existem como total por noite e por tipo.
"""

from __future__ import annotations

import json
import math
import threading
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import requests

from ..daily_games import EASTERN
from ..entity_ids import normalized_name
from ..live_providers import FeedClient, ProviderError, team_code
from ..live_store import cache_get, cache_put, get_state, set_state
from . import service, tracker
from .grading import select_top_picks, under_against_projection
from .markets import PROP_MARKETS, player_profile
from .odds_feed import _decimal

PROPLAB_URL = "https://nbaproplab.com/api/v1"
LAZYEDGE_URL = "https://api.lazyedge.net/v1/mcp"
LAZYEDGE_GAMES_URL = "https://lazyedge.net/data/nba-results.csv"
LAZYEDGE_SEALS_URL = "https://api.lazyedge.net/api/proof"
AGENT = {"User-Agent": "mcp-client/1.0"}
CACHE_SECONDS = 1800
LAZYEDGE_STATE = "external:lazyedge"
LAZYEDGE_DAYS_PER_VISIT = 25  # sem chave, eles aceitam 30 consultas por minuto
EMPTY_SEALS_STATE = "external:lazyedge:empty_seals"  # arquivos lidos que não trazem prop nenhum
SEALS_PER_VISIT = 12  # uma noite tem até 11 arquivos
PICKS_STATE = "external:picks:"  # + fonte: {dia: {chave: palpite}}
# Taxa de quem aceita o preço, por contrato: 5% × preço × (1 − preço) na Polymarket (esportes) e 7% na Kalshi.
# Vista em 2026-12-27; vale a menor das duas, para não exagerar o desconto.
EXCHANGE_FEE = 0.05
# Regra do dono para apostar um palpite do LazyEdge, contada desde RULE_FIRST. Trocar um dos números mistura
# duas regras no mesmo resultado: troque a data junto.
RULE_CHANCE, RULE_ODDS, RULE_FIRST = 0.65, 1.53, "2026-12-28"
RULE_SOURCE = "lazyedge:rule"
# Vantagem deste tamanho é preço de linha sem negócio: em 02/12/2026, Over 5,5 assistências de um jogador
# aparecia a 74% e Over 3,5 a 4%. Até 27/12 são 29 palpites, 17 deles impossíveis diante das outras linhas do
# jogador; abaixo deste corte, 1 em 9.408.
PHANTOM_EDGE = 0.25
# As melhores do dia. Montadas com os palpites de 16/11 a 27/12/2026: só o que vem depois é prova.
BEST_LIMIT, BEST_CHANCE, BEST_FIRST = 50, 0.6, "2026-12-28"
# Chance corrigida: logit = a + b × logit(preço) + c × logit(chance deles), ajustada nos mesmos dias (9.408
# palpites) e puxada de leve para o preço puro. A chance deles sozinha exagera.
REAL_CHANCE = (-0.0319, 0.8991, 0.1869)
GRADING_DAYS = 2  # depois disso a nota do dia não muda mais: sem resultado, ele não teve palpite
# Dois pedidos ao mesmo tempo (duas telas, ou a mesma em modo de desenvolvimento) passariam do limite juntos.
_LAZYEDGE_LOCK = threading.Lock()
FORMAT_ERRORS = (KeyError, IndexError, TypeError, ValueError)

PROPLAB_MARKETS = {
    "Points": "pts", "Rebounds": "reb", "Assists": "ast", "Threes": "fg3m", "Steals": "stl", "Blocks": "blk",
    "PtsReb": "pr", "PtsAst": "pa", "RebAst": "ra", "PtsRebAst": "pra", "Turnovers": "tov",
}  # fmt: skip
PROPLAB_STATUS = {
    "pending": "pendente", "hit": "ganha", "miss": "perdida", "void": "anulada", "push": "devolvida",
}  # fmt: skip
LAZYEDGE_MARKETS = {"pts": "pts", "reb": "reb", "ast": "ast", "3pm": "fg3m"}
LAZYEDGE_PARTS = {
    "expected to hit": "Esperado",
    "edge": "Vantagem",
    "high risk": "Alto risco",
    "priced in": "Sem vantagem",
}
CHANCE_BANDS = {
    "Até 55%": 0.55, "55% a 60%": 0.6, "60% a 65%": 0.65, "65% a 70%": 0.7, "70% ou mais": 1.01,
}  # fmt: skip
LAZYEDGE_RESULTS = {"won": "ganha", "lost": "perdida", "push": "devolvida"}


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


def _label(market: str | None, fallback: str) -> str:
    return PROP_MARKETS[market].label if market else fallback


def _row(label: str, settled: int, wins: int, profit: float | None, staked: float, **extra: Any) -> dict:
    return {
        "label": label,
        "settled": settled,
        "wins": wins,
        "win_rate": wins / settled if settled else None,
        "profit": profit,
        "roi": profit / staked if profit is not None and staked else None,
        "price": None,
        "roi_after_fee": None,
    } | extra


def _proplab_record(client: FeedClient, first: str) -> dict:
    return client.get(
        "PropLab",
        f"{PROPLAB_URL}/track-record",
        params={"league": "nba", "from": first},
        headers=AGENT,
        ttl=CACHE_SECONDS,
    )


def proplab_days(client: FeedClient, first: str) -> list[dict]:
    # shortcut: palpite sem odd publicada conta como apostado (38 de 739 na temporada, nenhum desde 28/11);
    # trocar se eles passarem a publicar quantos do dia têm odd.
    return [
        _day(r["date"], r["picksSettled"], r["hits"], r["picksSettled"], r["profit"])
        for r in sorted(_proplab_record(client, first)["dailyResults"], key=lambda r: r["date"])
    ]


def _proplab_pick(day: str, p: dict) -> dict:
    stat = p.get("statType") or p["stat"]
    market, team = PROPLAB_MARKETS.get(stat), p.get("teamAbbr")
    return {
        "date": day,
        "selection": p["playerName"],
        "team": team,
        "matchup": f"{team} x {p['opponentAbbr']}" if team else None,
        "stat": market,
        "market": _label(market, stat),
        "side": p["direction"],
        "line": p["line"],
        "odds": _decimal(str(p.get("odds") or "")),
        # A lista de recentes do registro só traz os Premium e não repete o selo.
        "group": p.get("ratingLabel", "PREMIUM").capitalize(),
        "probability": None,
        "status": PROPLAB_STATUS.get(p["outcome"], p["outcome"]),
        "value": p.get("actualValue"),
    }


def _pick_key(pick: dict) -> str:
    return f"{normalized_name(pick['selection'])}|{pick['market']}|{pick['side']}|{pick['line']}"


def proplab_picks(client: FeedClient, db_path: str | Path, first: str, today: str) -> dict[str, dict]:
    """Palpites guardados por dia. O quadro do dia e o anterior vêm completos, com odd e resultado; de dias
    mais antigos o JSON público só traz os Premium recentes."""
    board = client.get("PropLab", f"{PROPLAB_URL}/seo/board", headers=AGENT, ttl=CACHE_SECONDS)
    recent = _proplab_record(client, first)["recentGoodPicks"]
    saved = get_state(db_path, PICKS_STATE + "proplab", {})
    for pick in (_proplab_pick(p["date"], p) for p in recent):
        day, key = saved.setdefault(pick["date"], {}), _pick_key(pick)
        known = day.get(key, {})
        if known.get("status", "pendente") == "pendente":
            day[key] = known | {name: value for name, value in pick.items() if value is not None or not known}
    boards = [(board["slateDate"], board["picks"])]
    if last := board.get("lastResults"):
        boards.append((last["date"], last["picks"]))
    for day, picks in boards:
        if picks:
            saved[day] = {_pick_key(pick): pick for pick in (_proplab_pick(day, p) for p in picks)}
    return _settle_and_save(db_path, "proplab", saved, today)


def _settle_and_save(db_path: str | Path, source: str, saved: dict[str, dict], today: str) -> dict[str, dict]:
    """Fecha com o nosso box score o que a fonte não fechou e guarda. Nome que não está no banco fica
    pendente: sem isso, um nome escrito de outro jeito viraria "não jogou"."""
    pending = [
        pick
        for day, picks in saved.items()
        for pick in picks.values()
        if day < today and pick["status"] == "pendente" and pick["stat"] and pick["team"]
    ]
    context = service.load_context(db_path)
    history = context["history"]
    if pending and not history.empty:
        season = history.loc[history["season"].eq(history["season"].max())]
        names = {name: normalized_name(name) for name in season["player_name"].unique()}
        players = tracker.index_by_day(season.assign(name=season["player_name"].map(names)), "name")
        teams = tracker.index_by_day(context["team_table"], "team")
        for pick in pending:
            name = normalized_name(pick["selection"])
            bet = pick | {
                "bet_type": "player", "player_id": name, "market": pick["stat"], "game_date": pick["date"],
                "game_key": "",
            }  # fmt: skip
            result = tracker.resolve(bet, players, teams) if name in names.values() else None
            if result:
                pick["status"], pick["value"] = result
    set_state(db_path, PICKS_STATE + source, saved)
    return saved


def _phantom(pick: dict) -> bool:
    return bool(
        pick["probability"] and pick["odds"] and pick["probability"] - 1 / pick["odds"] >= PHANTOM_EDGE
    )


def _listed(picks: dict[str, dict]) -> list[dict]:
    """O que as telas mostram e medem: grupo e lucro de cada palpite, sem os de preço que não existia."""
    return [
        pick
        # Os arquivos públicos do LazyEdge não trazem o grupo: sai da mesma regra do jogo grátis.
        | ({"group": tracker.pick_group(pick["probability"], pick["odds"])} if pick.get("seal") else {})
        | {
            "profit": None
            if pick["status"] == "pendente"
            else tracker._profit(pick["status"], 1.0, pick["odds"])
        }
        for pick in picks.values()
        if not _phantom(pick)
    ]


def _lazyedge(tool: str, **arguments: Any) -> Any:
    call: dict[str, Any] = {"name": tool, "arguments": arguments}
    reply = requests.post(
        LAZYEDGE_URL,
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": call},
        headers={**AGENT, "Accept": "application/json, text/event-stream"},
        timeout=(3, 12),
    )
    reply.raise_for_status()
    return json.loads(reply.json()["result"]["content"][0]["text"])


def _lazyedge_day(day: str, closed: bool) -> dict | None:
    """Resultado publicado do dia: palpites, acertos e preço médio pago. None = sem palpite ou, no dia recente
    (`closed` falso), ainda com jogo sem nota."""
    totals = _lazyedge("results", sport="nba", date=day)["totals"]
    props = totals["props_main"]
    if not props or (not closed and totals["graded"] < totals["games"]):
        return None
    stats = {stat: [r["n"], r["won"], r["avg_price"]] for stat, r in props.get("by_stat", {}).items()}
    return {"settled": props["n"], "wins": props["won"], "price": props["avg_price"], "stats": stats}


def lazyedge_days(db_path: str | Path, first: str, today: date) -> tuple[list[dict], str | None]:
    """Uma consulta por dia, do mais novo ao mais antigo. O dia com nota fica guardado; a temporada completa
    entra aos poucos, `LAZYEDGE_DAYS_PER_VISIT` por abertura da página."""
    saved = get_state(db_path, LAZYEDGE_STATE, {})
    past = [
        (today - timedelta(n)).isoformat() for n in range(1, (today - date.fromisoformat(first)).days + 1)
    ]
    # Duas telas abertas no mesmo minuto passariam do limite deles: a segunda só confere os dias recentes.
    limit = GRADING_DAYS + 1 if cache_get(db_path, LAZYEDGE_STATE, 60) else LAZYEDGE_DAYS_PER_VISIT
    cache_put(db_path, LAZYEDGE_STATE, "1")
    # Dia guardado sem o detalhe por tipo (versão anterior desta tela) entra de novo na fila.
    missing = [d for d in past if d not in saved or (saved[d] and "stats" not in saved[d])][:limit]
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


def _lazyedge_pick(
    day: str, matchup: str, r: dict, side: str, price: float | None, chance: float, **extra: Any
) -> dict:
    market = LAZYEDGE_MARKETS.get(r["stat"])
    return {
        "date": day,
        "selection": r["player"],
        "team": team_code(r["team"]),
        "matchup": matchup,
        "stat": market,
        "market": _label(market, r["stat"]),
        "side": side,
        "line": r["line"],
        "odds": round(1 / price, 4) if price else None,
        "probability": chance,
        "status": "pendente",
        "value": None,
    } | extra


def _sealed_picks(day: str, game: dict) -> list[dict]:
    """O que entra no registro deles: a linha mais perto de 50 centavos de cada jogador em pontos, rebotes e
    assistências, no lado que eles acham mais provável, ao preço médio entre compra e venda, sem taxa."""
    main: dict[tuple[str, str], dict] = {}
    for r in sorted(game["props"], key=lambda r: (round(abs((r["market_over"] or 0) - 0.5), 4), r["line"])):
        if r["stat"] in ("pts", "reb", "ast") and r["market_over"] and r["p_over"] is not None:
            main.setdefault((r["player"], r["stat"]), r)
    picks = []
    for r in main.values():
        over = r["p_over"] >= 0.5
        price = r["market_over"] if over else 1 - r["market_over"]
        chance = round(r["p_over"] if over else 1 - r["p_over"], 4)
        matchup = f"{team_code(game['away'])} @ {team_code(game['home'])}"
        picks.append(_lazyedge_pick(day, matchup, r, "Over" if over else "Under", price, chance))
    return picks


def lazyedge_sealed(client: FeedClient, db_path: str | Path, today: str) -> None:
    """Guarda os props dos arquivos públicos ainda não lidos, só de dias encerrados. O que já foi lido fica
    salvo mesmo que um arquivo falhe no meio."""

    def eastern_day(moment: str) -> str:
        return datetime.fromisoformat(moment).astimezone(EASTERN).date().isoformat()

    index = client.get("LazyEdge", LAZYEDGE_SEALS_URL, headers=AGENT, ttl=CACHE_SECONDS)["seals"]
    saved = get_state(db_path, PICKS_STATE + "lazyedge", {})
    empty = get_state(db_path, EMPTY_SEALS_STATE, [])
    # O número do arquivo fica no próprio palpite: se outro processo gravar por cima (tarefa diária e app ao
    # mesmo tempo), o arquivo perdido volta a ser lido.
    read = {p.get("seal") for picks in saved.values() for p in picks.values()} | set(empty)
    new = [
        int(s["id"])
        for s in index
        if s["sport"] == "NBA"
        and s["open"]
        and s["id"] not in read
        and eastern_day(s["window_start"]) < today
    ][:SEALS_PER_VISIT]
    if not new:
        return
    try:
        for seal in new:
            games = client.get("LazyEdge", f"{LAZYEDGE_SEALS_URL}/{seal}/file", headers=AGENT)["games"]
            found = False
            for game in games:
                day = eastern_day(game["start"])
                picks = [pick | {"seal": seal} for pick in _sealed_picks(day, game)]
                found = found or bool(picks)
                # O número do arquivo é o que vale no registro: troca o do jogo grátis do mesmo prop.
                sealed = {(p["selection"], p["market"]) for p in picks}
                kept = {
                    key: p
                    for key, p in saved.get(day, {}).items()
                    if (p["selection"], p["market"]) not in sealed
                }
                saved[day] = kept | {_pick_key(p): p for p in picks}
            if not found:
                empty.append(seal)
    finally:
        set_state(db_path, PICKS_STATE + "lazyedge", saved)
        set_state(db_path, EMPTY_SEALS_STATE, empty)


def lazyedge_picks(db_path: str | Path, today: str) -> dict[str, dict]:
    """Props do jogo grátis do dia, guardados com o último número antes do jogo. O resultado é o nosso box
    score: o LazyEdge não publica a nota palpite por palpite."""
    saved = get_state(db_path, PICKS_STATE + "lazyedge", {})
    if cache_get(db_path, PICKS_STATE + "lazyedge", CACHE_SECONDS) is None:
        rows = _lazyedge("nba_props", limit=60)  # o máximo deles; sem isso vêm só 25
        picks = [
            _lazyedge_pick(
                today,
                " @ ".join(team_code(team) for team in r["matchup"].split(" @ ")),
                r,
                r["side"].capitalize(),
                r["trading_at"],
                r["our_chance"],
                group=LAZYEDGE_PARTS.get(r["part"], r["part"]),
                projection=r.get("our_projection"),
                minutes=r.get("projected_minutes"),
                as_of=r.get("as_of"),
            )
            for r in (rows if isinstance(rows, list) else [])  # sem jogo no dia, vem só um aviso
            if r["phase"] == "pregame" and "line" in r  # sem linha no mercado, é só projeção
        ]
        if picks:
            saved[today] = {_pick_key(pick): pick for pick in picks}
        cache_put(db_path, PICKS_STATE + "lazyedge", "1")
    return _settle_and_save(db_path, "lazyedge", saved, today)


def lazyedge_rule(db_path: str | Path, today: str) -> dict[str, dict]:
    """Palpites do jogo grátis que cumprem a regra, um por jogador, com a melhor odd das casas.

    Cada um fica como estava na primeira vez em que cumpriu: é o que dava para apostar. O arquivo público do
    dia seguinte traz outro número e a odd muda, e nenhum dos dois mexe no que já foi guardado."""
    kept = get_state(db_path, PICKS_STATE + RULE_SOURCE, {})
    for day, picks in get_state(db_path, PICKS_STATE + "lazyedge", {}).items():
        free = [
            p
            for p in picks.values()
            if day >= RULE_FIRST
            and not p.get("seal")
            and p["stat"] in tracker.MAIN_MARKETS
            and p["probability"] >= RULE_CHANCE
            and (p.get("projection") is None or (p["projection"] > p["line"]) == (p["side"] == "Over"))
        ]
        if not free:
            continue
        quotes = get_state(db_path, f"odds_board:{day}", []) or []
        best = {(q["selection_key"], q["line"]): q for q in sorted(quotes, key=lambda q: q["odds"])}
        for p in sorted(free, key=lambda p: -p["probability"]):
            name = normalized_name(p["selection"])
            quote = best.get((f"{name}|{p['stat']}|{p['side']}", p["line"]))
            if quote and quote["odds"] >= RULE_ODDS:
                house = {key: quote[key] for key in ("odds", "bookmaker")} | {"odds_at": quote["updated_at"]}
                kept.setdefault(day, {}).setdefault(name, p | house)
    return _settle_and_save(db_path, RULE_SOURCE, kept, today)


def lazyedge_games(client: FeedClient) -> list[dict]:
    """Vencedor, spread e total de todos os jogos da temporada, com o resultado publicado."""
    table = client.get("LazyEdge", LAZYEDGE_GAMES_URL, headers=AGENT, ttl=CACHE_SECONDS, csv=True)

    def number(value: str) -> float | None:
        return float(value) if value else None

    return [
        {
            "date": g["game_date"],
            "matchup": f"{g['away_team']} @ {g['home_team']}",
            "score": f"{g['away_pts']}-{g['home_pts']}",
            "winner": g["our_pick"],
            "chance": float(g["our_pick_pct"]) / 100,
            "winner_status": LAZYEDGE_RESULTS.get(g["pick_result"]),
            "favorite_status": LAZYEDGE_RESULTS.get(g["favorite_result"]),
            "spread_team": g["spread_pick"],
            "spread_line": number(g["spread_pick_line"]),
            "spread_status": LAZYEDGE_RESULTS.get(g["spread_result"]),
            "total_side": g["total_pick"].capitalize(),
            "total_line": number(g["total_close"]),
            "total_status": LAZYEDGE_RESULTS.get(g["total_result"]),
        }
        for g in table.sort_values("game_date", ascending=False, kind="stable").to_dict("records")
    ]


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


def _season_start(db_path: str | Path, today: date) -> str:
    history = service.load_context(db_path)["history"]
    if history.empty:
        return today.isoformat()
    return history.loc[history["season"].eq(history["season"].max()), "game_date"].min().date().isoformat()


SOURCES: dict[str, dict[str, Any]] = {
    "proplab": {"key": "proplab", "name": "PropLab", "url": "https://nbaproplab.com/track-record"},
    "lazyedge": {"key": "lazyedge", "name": "LazyEdge", "url": "https://lazyedge.net/results/nba"},
}


def _attempt(errors: list[str], load: Callable[..., Any], *args: Any) -> Any:
    """Uma parte fora do ar vira aviso (e None) e não derruba o resto da tela."""
    try:
        return load(*args)
    except ProviderError as error:
        errors.append(str(error))
    except requests.RequestException:
        errors.append("palpites do dia sem resposta")
    except FORMAT_ERRORS:
        errors.append("o formato da resposta mudou")
    return None


def _load(
    db_path: str | Path, source: str, client: FeedClient, first: str, today: date
) -> tuple[list[dict], dict[str, dict], list[str]]:
    """Dia a dia, palpites guardados e avisos de uma fonte."""
    errors: list[str] = []
    if source == "proplab":
        daily = _attempt(errors, proplab_days, client, first)
        picks = _attempt(errors, proplab_picks, client, db_path, first, today.isoformat())
    else:
        with _LAZYEDGE_LOCK:
            daily, failure = lazyedge_days(db_path, first, today)
            errors += [failure] if failure else []
            # Antes também: o arquivo público troca os números do jogo grátis de ontem, e a tarefa diária
            # consulta as odds depois de passar por aqui.
            _attempt(errors, lazyedge_rule, db_path, today.isoformat())
            _attempt(errors, lazyedge_sealed, client, db_path, today.isoformat())
            picks = _attempt(errors, lazyedge_picks, db_path, today.isoformat())
            _attempt(errors, lazyedge_rule, db_path, today.isoformat())
    if picks is None:  # fonte fora do ar: vale o que já estava guardado
        picks = get_state(db_path, PICKS_STATE + source, {})
    return daily or [], picks, errors


def _error(errors: list[str]) -> str | None:
    return "; ".join(dict.fromkeys(errors)) or None


def _proplab_tables(client: FeedClient, first: str) -> list[dict]:
    record = _proplab_record(client, first)

    def row(label: str, r: dict) -> dict:
        return _row(label, r["picks"], r["hits"], r["profit"], r.get("priced", 0))

    tiers = [row("Premium", record["goodPicks"]), row("Standard", record["marginalPicks"])]
    stats = [
        row(_label(PROPLAB_MARKETS.get(r["statType"]), r["label"]), r)
        for r in sorted(record["byStat"], key=lambda r: -r["picks"])
    ]
    return [{"title": "Por selo", "rows": tiers}, {"title": "Por tipo de aposta", "rows": stats}]


def _lazyedge_tables(db_path: str | Path, first: str) -> list[dict]:
    """Props da temporada por tipo, com o retorno antes e depois da taxa dos mercados de previsão."""
    saved = get_state(db_path, LAZYEDGE_STATE, {})
    days = [r for day, r in saved.items() if r and day >= first]
    groups = {"Todos os props": [(r["settled"], r["wins"], r["price"]) for r in days]} | {
        PROP_MARKETS[stat].label: [r["stats"][stat] for r in days if stat in r.get("stats", {})]
        for stat in ("pts", "reb", "ast")
    }
    rows = []
    for label, parts in groups.items():
        n, wins = sum(p[0] for p in parts), sum(p[1] for p in parts)
        if n:
            profit = sum(won / price - bets for bets, won, price in parts)
            fee = sum(bets * EXCHANGE_FEE * (1 - price) for bets, _, price in parts)
            price = sum(bets * price for bets, _, price in parts) / n
            rows.append(_row(label, n, wins, profit, n, price=price, roi_after_fee=(profit - fee) / n))
    return [{"title": "Props por tipo de aposta", "rows": rows}] if rows else []


def _game_table(games: list[dict]) -> dict:
    """Acertos dos palpites de jogo. O LazyEdge não publica o preço deles: sem lucro."""
    rows = []
    for label, field in (
        ("Vencedor", "winner_status"),
        ("Favorito do mercado", "favorite_status"),
        ("Spread", "spread_status"),
        ("Total de pontos", "total_status"),
    ):
        results = [g[field] for g in games]
        wins = results.count("ganha")
        rows.append(_row(label, wins + results.count("perdida"), wins, None, 0))
    return {"title": "Palpites de jogo", "hint": "spread e total empatam com 52,4% na odd 1,91", "rows": rows}


def source_report(db_path: str | Path, source: str, today: date) -> dict:
    """Tela de uma fonte: temporada, tipos de aposta, dia a dia e cada palpite que ela publica."""
    first, client = _season_start(db_path, today), FeedClient(db_path)
    daily, picks, errors = _load(db_path, source, client, first, today)
    games: list[dict] = []
    if source == "proplab":
        tables = _attempt(errors, _proplab_tables, client, first) or []
    else:
        games = _attempt(errors, lazyedge_games, client) or []
        tables = [*_lazyedge_tables(db_path, first), *([_game_table(games)] if games else [])]
    return SOURCES[source] | {
        "error": _error(errors),
        "exchange_fee": EXCHANGE_FEE if source == "lazyedge" else None,
        "season": summary(daily),
        "daily": daily[::-1],
        "tables": tables,
        "picks": [pick for day in sorted(picks, reverse=True) for pick in _listed(picks[day])],
        "games": games,
    }


def _picks_row(label: str, picks: list[dict]) -> dict:
    closed = [p for p in picks if p["status"] in ("ganha", "perdida") and p["odds"]]
    if not closed:
        return _row(label, 0, 0, None, 0)
    n, wins = len(closed), sum(p["status"] == "ganha" for p in closed)
    profit, price = sum(p["profit"] for p in closed), sum(1 / p["odds"] for p in closed) / n
    return _row(label, n, wins, profit, n, price=price, roi_after_fee=profit / n - EXCHANGE_FEE * (1 - price))


def _record(label: str, picks: list[dict]) -> dict:
    """Resultado de uma lista de indicações, com a chance que o LazyEdge dizia e a margem de erro por jogo."""
    from ..ml.registry import cluster_bootstrap

    closed = [p for p in picks if p["status"] in ("ganha", "perdida")]
    return _picks_row(label, picks) | {
        "days": len({p["date"] for p in closed}),
        "said": float(np.mean([p["probability"] for p in closed])) if closed else None,
        "ci95": cluster_bootstrap(
            np.array([p["profit"] for p in closed]),
            np.array([f"{p['date']}|{p['matchup']}" for p in closed]),
        )
        if closed
        else None,
    }


def _real_chance(chance: float, odds: float) -> float:
    def logit(p: float) -> float:
        p = min(max(p, 0.01), 0.99)  # chance ou preço de 100% daria infinito
        return math.log(p / (1 - p))

    base, price, said = REAL_CHANCE
    return 1 / (1 + math.exp(-(base + price * logit(1 / odds) + said * logit(chance))))


BEST_ORDERS: dict[str, tuple[str, Callable[[dict], float]]] = {
    "balance": ("Equilíbrio", lambda p: p["probability"]),
    "hit": ("Mais acerto", lambda p: _real_chance(p["probability"], p["odds"])),
    "edge": ("Maior vantagem", lambda p: p["probability"] - 1 / p["odds"]),
}


def _lazyedge_best(picks: list[dict], order: str) -> list[dict]:
    """As melhores de um dia: chance de 60% ou mais, acima do acerto que empata. Pode ter menos de 50."""
    good = [
        p
        for p in picks
        if p["stat"] in tracker.MAIN_MARKETS
        and p["odds"]
        and p["probability"] >= BEST_CHANCE
        and round(p["probability"] - 1 / p["odds"], 3) > 0  # a odd guardada é arredondada
    ]
    return sorted(good, key=BEST_ORDERS[order][1], reverse=True)[:BEST_LIMIT]


def _lazyedge_top(picks: list[dict]) -> list[dict]:
    """Indicações de um dia, com os limites das nossas (`select_top_picks`) e a chance do LazyEdge."""
    return select_top_picks(
        [
            pick
            | {
                "game_key": pick["matchup"],
                "player_id": pick["selection"],
                "hit_probability": pick["probability"],
                "top_pick_eligible": pick["stat"] in tracker.MAIN_MARKETS
                and not under_against_projection(pick["side"], pick.get("projection"), pick["line"]),
            }
            for pick in picks
        ]
    )


def lazyedge_board(db_path: str | Path, today: date, day: date, ours: list[dict]) -> dict:
    """Betting Intelligence do LazyEdge: palpites do dia com o histórico do jogador e, se a nossa consulta de
    odds tiver o mesmo prop (`ours`: cards do quadro), a odd da casa; e o que cada tipo rendeu até ontem."""
    _, saved, errors = _load(db_path, "lazyedge", FeedClient(db_path), _season_start(db_path, today), today)
    listed = {when: _listed(picks) for when, picks in saved.items()}
    tops = {when: _lazyedge_top(picks) for when, picks in listed.items()}
    past = [p for when, picks in listed.items() if when < today.isoformat() for p in picks]
    indicated = [p for when, picks in tops.items() if when < today.isoformat() for p in picks]
    best = {
        order: {when: _lazyedge_best(picks, order) for when, picks in listed.items()} for order in BEST_ORDERS
    }
    rule = {
        when: _listed(picks)
        for when, picks in sorted(get_state(db_path, PICKS_STATE + RULE_SOURCE, {}).items(), reverse=True)
    }

    history = service.load_context(db_path)["history"]
    players: dict[str, pd.DataFrame] = {}
    if not history.empty:
        rows = history.loc[
            history["season"].eq(history["season"].max()) & history["game_date"].lt(pd.Timestamp(day))
        ]
        names = {name: normalized_name(name) for name in rows["player_name"].unique()}
        players = {str(name): games for name, games in rows.groupby(rows["player_name"].map(names))}
    house = {
        (normalized_name(c["selection"]), c["market"], c["side"], c["line"]): {
            key: c[key] for key in ("odds", "bookmaker", "probability")
        }
        for c in ours
        if c["bet_type"] == "player" and c["odds"]
    }
    top = {_pick_key(p) for p in tops.get(day.isoformat(), [])}
    ranks: dict[str, dict[str, int]] = {}
    for order, days in best.items():
        for place, p in enumerate(days.get(day.isoformat(), []), 1):
            ranks.setdefault(_pick_key(p), {})[order] = place
    ruled = {_pick_key(p): p for p in rule.get(day.isoformat(), [])}
    cards = []
    for pick in listed.get(day.isoformat(), []):
        name = normalized_name(pick["selection"])
        cards.append(
            pick
            | {
                "top_pick": _pick_key(pick) in top,
                "rule": ruled.get(_pick_key(pick)),
                "best": ranks.get(_pick_key(pick)),
                "real_chance": _real_chance(pick["probability"], pick["odds"]) if pick["odds"] else None,
                "house": house.get((name, pick["stat"], pick["side"], pick["line"])),
                "profile": player_profile(players[name], pick["stat"], games=10)
                if name in players and pick["stat"]
                else None,
            }
        )

    def table(title: str, labels: Iterable[str], kind: Callable[[dict], str | None]) -> dict:
        return {
            "title": title,
            "rows": [_picks_row(label, [p for p in past if kind(p) == label]) for label in labels],
        }

    return {
        "error": _error(errors),
        "day": day.isoformat(),
        "today": today.isoformat(),
        "first": min(saved, default=None),
        "exchange_fee": EXCHANGE_FEE,
        "cards": sorted(cards, key=lambda c: (not c["top_pick"], -c["probability"])),
        "indicated": _record("Indicações", indicated),
        "best": [
            {
                "key": order,
                "label": BEST_ORDERS[order][0],
                "rows": [
                    _record(label, [p for when, ps in days.items() if start <= when < end for p in ps])
                    for label, start, end in (
                        ("Dias usados para montar a lista", "", BEST_FIRST),
                        ("Dias novos", BEST_FIRST, today.isoformat()),
                    )
                ],
            }
            for order, days in best.items()
        ],
        "rule": _record("Regra", [p for picks in rule.values() for p in picks])
        | {
            "chance": RULE_CHANCE,
            "odds": RULE_ODDS,
            "first": RULE_FIRST,
            "picks": [p for picks in rule.values() for p in picks],
        },
        "tables": [
            table("Por grupo", tracker.GROUPS, lambda p: p["group"]),
            table(
                "Por faixa de chance",
                CHANCE_BANDS,
                lambda p: next(label for label, top in CHANCE_BANDS.items() if p["probability"] < top),
            ),
            table("Por palpite", ("Over", "Under"), lambda p: p["side"]),
            table(
                "Por tipo de aposta",
                [PROP_MARKETS[m].label for m in tracker.MAIN_MARKETS],
                lambda p: p["market"],
            ),
        ],
    }


def comparison(db_path: str | Path, tracker_path: str | Path, today: date) -> dict:
    """Cada fonte nos dias em que as automáticas já fecharam e na temporada inteira. Uma fonte fora do ar
    vira aviso e não derruba as outras."""
    ours = our_days(tracker_path)
    common = {d["date"] for d in ours}
    first = _season_start(db_path, today)
    client = FeedClient(db_path)

    sources: list[dict[str, Any]] = [
        {"key": "nosso", "name": "Nossas automáticas", "url": None, "error": None, "daily": ours}
    ]
    picks: dict[str, dict[str, dict]] = {}
    for key, info in SOURCES.items():
        daily, picks[key], errors = _load(db_path, key, client, first, today)
        sources.append(info | {"daily": daily, "error": _error(errors)})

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
            *(
                {"key": key, "name": SOURCES[key]["name"], "picks": _listed(saved.get(today.isoformat(), {}))}
                for key, saved in picks.items()
            ),
        ],
    }
