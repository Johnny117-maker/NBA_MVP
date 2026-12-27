"""Preço final (fechamento) da Pinnacle nos palpites automáticos e nas apostas reais: a régua do motor.

Pedido do dono em 2026-12-27. Comparar a odd pega com o fechamento sem margem mostra se um palpite valia a
pena com muito menos sorte no meio do que contar acertos. Só mede: não entra na projeção, na chance nem na
escolha dos palpites.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

import numpy as np
from scipy.optimize import brentq

from ..entity_ids import normalized_name
from ..live_providers import ApiKeys, FeedClient, ProviderError
from . import tracker

HOST = "sports-betting-odds-arbitrage-api.p.rapidapi.com"
URL = f"https://{HOST}/v1/player-props/history"
PAGE_GAMES = 10  # máximo de jogos por pedido no plano grátis
# shortcut: depois de 10 dias sem a tarefa diária nem o botão "liquidar", as automáticas antigas ficam sem
# fechamento; aumentar custa só mais pedidos. Apostas reais são poucas e não têm limite.
DAYS_BACK = 10
GRADING_DAYS = 2  # depois disso o dia vale como está: a Pinnacle pode não ter cotado algum jogo
MARKETS = {"Points": "pts", "Rebounds": "reb", "Assists": "ast"}
# A Pinnacle só publica a linha principal; a chance nas outras sai de uma binomial negativa com esta
# dispersão, ajustada em 24/10 a 30/11/2026. Em dezembro (4.007 linhas) previsto e real diferiram até 2,5
# pontos em quase todas as distâncias e 3,4 no pior caso (8 pontos acima da linha, Over superestimado).
SHAPES = {"pts": 1 / 0.16, "reb": 1 / 0.04, "ast": 1 / 0.04}
# shortcut: todos os nomes diferentes dos nossos de 24/10 a 26/12/2026; acrescentar quando faltar alguém.
NAMES = {
    "dariusacuff": "dariusacuffjr",
    "jaimejaquez": "jaimejaquezjr",
    "mikelbrown": "mikelbrownjr",
    "robertwilliams": "robertwilliamsiii",
    "ronaldholland": "ronaldhollandii",
}

logger = logging.getLogger(__name__)


def fair_over(market: str, close_line: float, close_fair: float, line: float) -> float:
    """Chance do Over em `line` segundo o fechamento sem margem, que é da linha `close_line`."""
    from ..ml.calibration import over_probability

    if line == close_line:
        return close_fair
    shape = {"kind": "negbin", "shape": SHAPES[market]}

    def chance(mean: float, at: float) -> float:
        return float(over_probability(shape, np.asarray(mean), np.asarray(at)))

    return chance(brentq(lambda mean: chance(mean, close_line) - close_fair, 0.01, 200), line)


def _day_props(client: FeedClient, day: str, closed: bool) -> list[dict]:
    """Props do dia com resultado. A resposta fica em disco e nunca é pedida de novo; dia recente (`closed`
    falso) ainda sem o resultado de todos os jogos não é guardado."""
    folder = client.db_path.with_name("analyses") / "pinnacle_props"
    props: list[dict] = []
    offset, total = 0, 1
    while offset < total:
        path = folder / f"{day}_{offset}.json"
        if path.exists():
            page = json.loads(path.read_text(encoding="utf-8"))
        else:
            if not client.keys.pinnacle_props:
                return []
            page = client.get(
                "Pinnacle",
                URL,
                params={
                    "date": day,
                    "league": "NBA",
                    "graded_only": "true",
                    "limit": PAGE_GAMES,
                    "offset": offset,
                },
                headers={
                    "X-RapidAPI-Key": client.keys.pinnacle_props,
                    "X-RapidAPI-Host": HOST,
                    "User-Agent": "python",
                },
            )
            if page["totalGames"] < (1 if closed else max(1, _games(client.db_path, day))):
                return []
            folder.mkdir(parents=True, exist_ok=True)
            partial = path.with_suffix(".tmp")  # queda no meio da escrita não deixa um dia cortado
            partial.write_text(json.dumps(page), encoding="utf-8")
            partial.replace(path)
        props += page["props"]
        total = page["totalGames"]
        offset += PAGE_GAMES
    return props


def _games(db_path: Path, day: str) -> int:
    with closing(sqlite3.connect(db_path, timeout=15)) as connection:
        return connection.execute(
            "SELECT COUNT(DISTINCT game_id) FROM games WHERE substr(game_date,1,10)=?", (day,)
        ).fetchone()[0]


def fill(db_path: str | Path, tracker_path: str | Path, today: str, keys: ApiKeys | None = None) -> int:
    """Grava `pinnacle_fair` nas automáticas e apostas reais de jogador já liquidadas. Devolve quantas.

    Sem chave, usa só os dias já guardados. Falha da fonte vira aviso no log: a liquidação não depende disto.
    """
    limit = date.fromisoformat(today)
    with tracker.connect(tracker_path) as connection:
        bets = connection.execute(
            "SELECT id, game_date, selection, market, side, line FROM bets WHERE pinnacle_fair IS NULL "
            "AND bet_type='player' AND status IN ('ganha','perdida') AND odds IS NOT NULL AND game_date < ? "
            "AND (kind='apostado' OR (origin IN ('auto','auto_todas') AND game_date >= ?))",
            (today, (limit - timedelta(DAYS_BACK)).isoformat()),
        ).fetchall()
    client, values = FeedClient(db_path, keys), []
    for day in sorted({bet["game_date"] for bet in bets}, reverse=True):
        try:
            props = _day_props(client, day, day < (limit - timedelta(GRADING_DAYS)).isoformat())
            closes = {}
            for p in props:
                if p["stat"] in MARKETS and p["closingLine"] % 1 == 0.5:
                    name = normalized_name(p["player"])
                    closes[NAMES.get(name, name), MARKETS[p["stat"]]] = (
                        p["closingLine"],
                        p["closingOverFairProb"],
                    )
            for bet in bets:
                close = closes.get((normalized_name(bet["selection"]), bet["market"]))
                if bet["game_date"] == day and close and bet["line"] % 1 == 0.5:
                    over = fair_over(bet["market"], *close, bet["line"])
                    values.append((over if bet["side"] == "Over" else 1 - over, bet["id"]))
        except (ProviderError, sqlite3.Error, OSError, KeyError, TypeError, ValueError) as error:
            logger.warning("Fechamento da Pinnacle de %s não gravado: %s", day, error)
    if values:
        with tracker.connect(tracker_path) as connection:
            connection.executemany("UPDATE bets SET pinnacle_fair=? WHERE id=?", values)
    return len(values)
