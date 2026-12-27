"""Painel Props: linha principal, contagem contra a linha, defesa do adversário e tipos de arremesso."""

import pandas as pd
import pytest

from src.betting.props_panel import allowed_by_team, highlights, panel_rows
from src.shot_features import shot_types
from tests.test_api import client  # noqa: F401  (fixture: banco temporário e segredos isolados)


def _card(side, line, fair, values, player_id=1, **extra):
    return {
        "type": "priced", "bet_type": "player", "player_id": player_id, "selection": f"J{player_id}",
        "team": "AAA", "opponent": "BBB", "matchup": "BBB @ AAA", "injury_status": None, "market": "pts",
        "market_label": "Pontos", "side": side, "line": line, "odds": 1.9, "bookmaker": "Casa",
        "fair_probability": fair, "implied_probability": 1 / 1.9, "hit_probability": 0.5,
        "profile": {"recent": [{"value": v} for v in values]},
    } | extra  # fmt: skip


def test_linha_principal_ultimos_10_e_empate_fora_da_conta():
    values = [50, 50, 10, 20, 20, 30, 30, 30, 5, 5, 40, 20]  # os dois primeiros já saíram dos últimos 10
    cards = [
        _card("Over", 25.5, 0.30, values),
        _card("Over", 20.0, 0.51, values),
        _card("Under", 20.0, 0.49, values),
        _card("Over", 1.5, 0.5, values, bet_type="game"),
        _card("Over", 1.5, None, values, type="reading"),
    ]
    (row,) = panel_rows(cards, pd.DataFrame(columns=["season"]))
    assert row["line"] == 20.0 and set(row["sides"]) == {"Over", "Under"}
    assert row["values"] == values[2:]
    assert (row["over"], row["under"]) == (4, 3)  # três jogos iguais à linha não contam
    assert row["defense"] is None


def test_destaques_exigem_5_jogos_odd_do_lado_e_jogador_disponivel():
    rows = panel_rows(
        [
            _card("Over", 9.5, 0.5, [10] * 10, player_id=1),
            _card("Over", 9.5, 0.5, [10] * 4, player_id=2),  # só 4 jogos
            _card("Under", 9.5, 0.5, [10] * 10, player_id=3),  # sem odd de Over
            _card("Over", 9.5, 0.5, [10] * 5 + [1] * 5, player_id=4),
            _card("Over", 9.5, 0.5, [10] * 10, player_id=5, injury_status="Fora"),
        ],
        pd.DataFrame(columns=["season"]),
    )
    assert [r["player_id"] for r in highlights(rows, "Over")] == [1, 4]
    assert [r["player_id"] for r in highlights(rows, "Under")] == [3]


def test_defesa_soma_o_time_por_jogo_so_na_temporada_atual():
    def game(season, day, opponent, *points):
        return [
            {"season": season, "game_date": pd.Timestamp(day), "game_id": day, "opponent": opponent, "pts": p}
            for p in points
        ]

    history = pd.DataFrame(
        game("2025-26", "2026-03-01", "AAA", 200)
        + game("2026-27", "2026-11-01", "AAA", 60, 40)
        + game("2026-27", "2026-11-03", "AAA", 80, 40)
        + game("2026-27", "2026-11-03", "BBB", 50, 40)
    )
    table = allowed_by_team(history, "pts")
    assert table["AAA"]["allowed"] == 110 and table["AAA"]["rank"] == 1
    assert table["BBB"]["allowed"] == 90 and table["BBB"]["rank"] == 2
    assert table["AAA"]["vs_league"] == pytest.approx(0.1)


def test_tipos_de_arremesso_contra_a_liga():
    shots = pd.DataFrame(
        {
            "action_type": [
                "Turnaround Hook Shot",
                "Driving Dunk Shot",
                "Pullup Jump shot",
                "Pullup Jump shot",
            ],
            "shot_type": ["2PT Field Goal", "2PT Field Goal", "3PT Field Goal", "3PT Field Goal"],
            "shot_made": [True, True, True, False],
        }
    )
    league = pd.DataFrame(
        {
            "action_type": ["Running Pull-Up Jump Shot", "Pullup Jump shot"],
            "shot_type": ["3PT Field Goal"] * 2,
            "attempts": [10, 30],
            "makes": [2, 10],
        }
    )
    labelled, types = shot_types(shots, league)
    assert list(labelled["kind"]) == ["Floater ou gancho", "Enterrada", "Pull-up", "Pull-up"]
    assert types.iloc[0][["kind", "points", "attempts", "makes"]].tolist() == ["Pull-up", 3, 2, 1]
    assert types.iloc[0]["league_fg_pct"] == pytest.approx(0.3)
    only_threes, _ = shot_types(shots, league, threes=True)
    assert len(only_threes) == 2
    none, no_types = shot_types(shots.iloc[:2], league, threes=True)  # pivô que não arremessa de 3
    assert none.empty and no_types.empty


def test_rota_do_painel(client):  # noqa: F811
    panel = client.get("/api/props/panel").json()
    assert {(r["player_id"], r["market"]) for r in panel["rows"]} == {(1, "pts"), (4, "pts")}
    row = next(r for r in panel["rows"] if r["player_id"] == 1)
    assert row["line"] == 17.5 and len(row["values"]) == 10
    detail = client.get("/api/players/1", params={"market": "pts"}).json()
    last10 = next(r for r in detail["hit_rates"] if r["window"] == "L10")
    assert (row["over"], row["under"]) == (last10["over"], last10["under"])  # igual à tela do jogador
    assert row["defense"] == detail["defenses"]["BBB"]
    assert panel["highlights"]["Under"][0]["player_id"] == 1  # o jogador 4 só tem odd de Over
    assert client.get("/api/players/1/shot-map").json()["shots"] == []  # banco sem arremessos
