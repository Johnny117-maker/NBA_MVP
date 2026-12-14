"""Regra do dono: não indicar Under quando a projeção fica acima da linha."""

from __future__ import annotations

from src.betting import grading
from src.betting.grading import under_against_projection


def test_regra_so_bloqueia_under_com_projecao_acima_da_linha():
    assert under_against_projection("Under", 19.0, 17.5)
    assert not under_against_projection("Under", 17.0, 17.5)
    assert not under_against_projection("Under", 17.5, 17.5)  # projeção na linha: não está acima
    assert not under_against_projection("Over", 19.0, 17.5)
    assert not under_against_projection("Under", None, 17.5)


def test_under_com_ev_alto_e_projecao_acima_sai_das_oportunidades(monkeypatch):
    from src.betting import service
    from src.live_types import LiveGame

    game = LiveGame("x1", "teste", "2026-12-14", "2026-27", "AAA", "BBB", "pre", "2026-12-14T00:00Z")
    player = {"player_id": 1, "player_name": "Jogador 1", "team": "AAA"}
    prior = {"mean": 19.0, "shape": 50.0, "minutes": 34.0}
    ctx = grading.Context(season_games=20, history_games=40, coefficient_of_variation=0.3)
    # Under a 2,40 com P 45%: EV +8%, edge +3,3 p.p. e mercado dentro da faixa validada.
    quote = {"odds": 2.4, "bookmaker": "Casa", "fair_probability": None, "updated_at": None}
    ml = {"mean": 19.0, "low": 12.0, "high": 26.0, "over": 0.55, "under": 0.45, "base_over": 0.55}
    ml["model"] = {}
    # Sem a regra, a classificação seria uma oportunidade.
    plain = grading.assess(0.45, 0.45 * 2.4 - 1, 0.45 - 1 / 2.4, ctx, 1 / 2.4, grading.PROP_VALIDATED_RANGE)
    assert plain.grade == grading.MODERATE
    card = service._player_card(game, player, "pts", prior, {}, "Under", 17.5, quote, ctx, None, None, ml)
    assert card["expected_value"] > 0.05  # o EV continua visível e honesto
    assert card["grade"] == grading.NO_EDGE
    assert card["reasons"][0] == grading.UNDER_ABOVE_PROJECTION
    over = service._player_card(game, player, "pts", prior, {}, "Over", 17.5, quote, ctx, None, None, ml)
    assert grading.UNDER_ABOVE_PROJECTION not in over["reasons"]
