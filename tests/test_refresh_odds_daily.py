"""Janela da consulta automática diária de odds (sem rede: só a regra de horário)."""

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

spec = importlib.util.spec_from_file_location(
    "refresh_odds_daily", Path(__file__).resolve().parents[1] / "scripts" / "refresh_odds_daily.py"
)
assert spec and spec.loader
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

NOW = datetime(2026, 12, 21, 22, 15, tzinfo=UTC)  # 17:15 ET


def game(kickoff, state="pre"):
    return SimpleNamespace(state=state, kickoff=kickoff)


def test_consulta_dentro_da_janela_e_so_uma_vez():
    games = [game("2026-12-22T00:00:00Z"), game("2026-12-22T03:00:00Z")]
    assert module.should_fetch(games, NOW, done=False) is None
    assert module.should_fetch(games, NOW, done=True) == "já consultado hoje"


def test_nao_consulta_cedo_nem_sem_jogo_aberto():
    assert "fora da janela" in module.should_fetch([game("2026-12-22T03:00:00Z")], NOW, done=False)
    started = [game("2026-12-21T20:00:00Z"), game("2026-12-21T23:00:00Z", state="live")]
    assert module.should_fetch(started, NOW, done=False) == "nenhum jogo aberto hoje"
    # Jogo da tarde já começou: vale o próximo ainda aberto.
    assert module.should_fetch(started + [game("2026-12-22T00:30:00Z")], NOW, done=False) is None


def test_sem_consulta_grava_os_palpites_que_esperavam_o_motor(monkeypatch):
    from api import main as api

    board, recorded = {"cards": []}, []
    monkeypatch.setattr(module, "read_live_games", lambda *_: [])
    monkeypatch.setattr(module, "get_state", lambda *_: {"quotes": 1})  # odds do dia já consultadas
    monkeypatch.setattr(api, "refresh_odds", lambda: pytest.fail("não pode gastar créditos"))
    monkeypatch.setattr(api, "get_board", lambda refresh: board)
    monkeypatch.setattr(api, "record_day_bets", lambda b: recorded.append(b) or {"auto_bets": 10})
    assert module.main() == 0
    assert recorded == [board]


@pytest.mark.parametrize(("total", "code"), [(7, 1), (9, 0)])
def test_so_mercados_em_observacao_nao_encerram_a_consulta_do_dia(monkeypatch, total, code):
    from api import main as api

    saved = []
    monkeypatch.setattr(module, "read_live_games", lambda *_: [])
    monkeypatch.setattr(module, "should_fetch", lambda *_: None)
    monkeypatch.setattr(module, "get_state", lambda *_: None)
    monkeypatch.setattr(module, "set_state", lambda *args: saved.append(args))
    monkeypatch.setattr(api, "refresh_odds", lambda: {"quotes": total, "observed_quotes": 7, "errors": []})
    assert module.main() == code
    assert bool(saved) == (code == 0)
