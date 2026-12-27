"""Consulta automática das odds reais, no máximo uma vez por dia (gasta créditos da The Odds API).

Roda ao fim de ATUALIZAR_DIARIO.bat. Só consulta quando o primeiro jogo ainda aberto do dia
começa em até WINDOW_HOURS; assim a tarefa das 19:15 (17:15 ET) pega a rodada da noite.
Montar o quadro depois da consulta grava todas as previsões em predictions.sqlite.
Sem consulta, monta o quadro com as odds já guardadas (não gasta créditos): quem consultou antes de
o motor do dia terminar tem os palpites gravados aqui.

shortcut: jogos que começam antes da janela das 19:15 (fins de semana à tarde) ficam sem
consulta automática; acrescentar outro horário na tarefa se fizerem falta.
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.betting import service  # noqa: E402
from src.live_store import get_state, read_live_games, set_state  # noqa: E402
from src.live_types import utc_now  # noqa: E402
from src.logging_setup import configure_logging  # noqa: E402

WINDOW_HOURS = 3
STATE_PREFIX = "odds_auto:"


def first_open_kickoff(games, now: datetime) -> datetime | None:
    kickoffs = [pd.to_datetime(g.kickoff, utc=True) for g in games if g.state == "pre" and g.kickoff]
    future = [k for k in kickoffs if k > now]
    return min(future).to_pydatetime() if future else None


def should_fetch(games, now: datetime, done: bool) -> str | None:
    """Motivo para não consultar, ou None quando é hora de consultar."""
    if done:
        return "já consultado hoje"
    first = first_open_kickoff(games, now)
    if first is None:
        return "nenhum jogo aberto hoje"
    if first - now > timedelta(hours=WINDOW_HOURS):
        return f"primeiro jogo aberto às {first.isoformat()}; fora da janela de {WINDOW_HOURS} h"
    return None


def main() -> int:
    configure_logging()
    from api import main as api

    now = utc_now()
    day = service.today_et(now)
    key = STATE_PREFIX + day.isoformat()
    games = read_live_games(api.db_path(), day.isoformat())
    skip = should_fetch(games, now, get_state(api.db_path(), key) is not None)
    if skip:
        print(f"Odds automáticas {day}: não consultadas ({skip}).")
        print(f"Palpites {day}: " + json.dumps(api.record_day_bets(api.get_board(refresh=True))))
        return 0
    result = api.refresh_odds()  # mesma rota do botão: trava, chave e gravação do quadro
    # Só mercados em observação não encerram o dia: sem PTS, REB e AST não há indicação.
    main_quotes = result["quotes"] - result["observed_quotes"]
    if main_quotes:
        set_state(api.db_path(), key, {"at": now.isoformat(), "quotes": result["quotes"]})
    print(f"Odds automáticas {day}: " + json.dumps(result, ensure_ascii=False))
    return 0 if main_quotes else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:  # a atualização diária segue; o motivo fica no log
        logging.getLogger(__name__).exception("Falha na consulta automática de odds")
        print(f"Odds automáticas: falha ({type(error).__name__}: {error})")
        sys.exit(1)
