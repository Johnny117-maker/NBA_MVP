"""Números dos gráficos do jogador: hit rate por janela e zonas de arremesso contra liga e defesa."""

from __future__ import annotations

import sqlite3

import pandas as pd
import pytest

from src.betting import grading
from src.betting.markets import filter_games, game_context, hit_rates
from src.betting.service import compare_sources
from src.shot_connector import SHOT_COLUMNS
from src.shot_storage import upsert_player_shots
from tests.test_api import client  # noqa: F401  (fixture: banco temporário e segredos isolados)


def _card(side: str, hit: float, projection: float, **extra) -> dict:
    eligible = not grading.under_against_projection(side, projection, 20.5)
    return {
        "market": "pts", "side": side, "line": 20.5, "odds": 1.9, "bookmaker": "Casa",
        "fair_probability": 0.5,
        "hit_probability": hit, "projection": projection, "top_pick_eligible": eligible, "risks": [],
    } | extra  # fmt: skip


def test_lado_a_lado_segue_as_regras_do_quadro():
    def result(*cards, line=20.5):
        return compare_sources(list(cards), line)

    # Under mais provável, mas com a projeção acima da linha: a plataforma não aponta lado nenhum.
    blocked = result(_card("Over", 0.47, 21.0), _card("Under", 0.53, 21.0))
    assert blocked["pick"] is None and blocked["note"] == grading.UNDER_ABOVE_PROJECTION
    under = result(_card("Over", 0.45, 19.0), _card("Under", 0.55, 19.0))
    assert under["pick"] == {"side": "Under", "probability": 0.55} and under["note"] is None
    out = result(_card("Over", 0.6, 22.0, top_pick_eligible=False))
    assert out["pick"] is None and "fora" in out["note"]
    steals = result(_card("Over", 0.6, 22.0, market="stl", top_pick_eligible=False))
    assert steals["pick"] is None and steals["note"] == grading.UNPROVEN_MARKET
    # Um lado só, com menos de 50%: não vira indicação do lado que a casa não cota.
    one = result(_card("Over", 0.4, 19.0, fair_probability=None))
    assert one["pick"] is None and set(one["sides"]) == {"Over"}
    assert one["sides"]["Over"]["market"] == pytest.approx(1 / 1.9 / 1.067)
    assert result(_card("Over", 0.6, 22.0), line=25.5)["sides"] == {}


def test_companheiro_trocado_nao_conta_como_desfalque_fora_do_periodo_no_time():
    days = pd.to_datetime(["2026-11-01", "2026-11-02", "2026-11-04", "2026-11-08", "2026-11-10"])

    def rows(pid, team, played):
        return [
            {"player_id": pid, "player_name": f"J{pid}", "team": team, "game_id": f"{team}{i}",
             "game_date": days[i], "season": "2026-27", "minutes": 30.0}
            for i in played
        ]  # fmt: skip

    history = pd.DataFrame(
        rows(1, "AAA", range(5))
        + rows(2, "AAA", [0, 2])  # lesionado: ausente em 1, 3 e 4
        + rows(3, "AAA", [2, 4])  # chegou no jogo 2: ausente só no 3
        + rows(4, "AAA", [0, 2])  # saiu depois do jogo 2: ausente só no 1
        + rows(4, "BBB", [3, 4])
    )
    context, teammates = game_context(history.loc[history["player_id"].eq(1)], history)
    assert [g["absent"] for g in context] == [[], [2, 4], [], [2, 3], [2]]
    assert [g["rest_days"] for g in context] == [None, 0, 1, 3, 1]
    assert {t["player_id"]: t["missed"] for t in teammates} == {2: 3, 3: 1, 4: 1}

    games = [{"i": i, "is_home": i % 2, "opponent": "X", "minutes": 30.0} | c for i, c in enumerate(context)]
    assert [g["i"] for g in filter_games(games, without=[2, 3])] == [3]
    assert [g["i"] for g in filter_games(games, rest="b2b")] == [1]
    assert [g["i"] for g in filter_games(games, venue="home", rest="2+")] == [3]


def test_hit_rate_conta_over_under_e_push_por_janela():
    values = [10, 20, 15, 15, 30, 5, 15]  # ordem cronológica: o último é o jogo mais recente
    rows = {r["window"]: r for r in hit_rates(values, 15)}
    expected = {"window": "L5", "games": 5, "over": 1, "under": 1, "push": 3, "mean": 16.0, "median": 15.0}
    assert rows["L5"] == expected
    assert rows["Temporada"]["games"] == 7
    assert (rows["Temporada"]["over"], rows["Temporada"]["under"], rows["Temporada"]["push"]) == (2, 2, 3)
    # Janela maior que o histórico usa todos os jogos, sem inventar partidas.
    assert rows["L30"]["games"] == 7 and rows["L30"]["mean"] == pytest.approx(sum(values) / 7)
    assert [r["window"] for r in hit_rates(values, 15.5)] == ["L5", "L10", "L15", "L30", "Temporada"]
    assert all(r["push"] == 0 for r in hit_rates(values, 15.5))


def test_hit_rate_sem_jogos():
    assert all(r["games"] == 0 and r["mean"] is None for r in hit_rates([], 10.5))


def _shot(event: int, player: int, team: str, opponent: str, zone: str, made: bool, three: bool) -> dict:
    row = {c: 0 for c in SHOT_COLUMNS}
    return row | dict(
        player_id=player,
        player_name=f"Jogador {player}",
        game_id=f"g{event % 3}",
        game_event_id=event,
        season="2026-27",
        game_date="2026-12-01",
        team_name=team,
        opponent=opponent,
        event_type="Made Shot" if made else "Missed Shot",
        action_type="Jump Shot",
        shot_type="3PT Field Goal" if three else "2PT Field Goal",
        shot_zone_basic=zone,
        shot_zone_area="Geometria PBP",
        shot_zone_range="",
        shot_distance=24.0 if three else 2.0,
        shot_attempted=1,
        shot_made=int(made),
        source="teste",
    )


def test_zonas_do_jogador_contra_liga_e_defesa(client, monkeypatch):  # noqa: F811
    from api import main
    from src import store

    atl, bos = "Atlanta Hawks", "Boston Celtics"
    shots = [
        # Jogador 1: 4 no aro (3 certos) e 2 de três (1 certo), todos contra Boston.
        *(_shot(i, 1, atl, bos, "Restricted Area", i < 3, False) for i in range(4)),
        *(_shot(10 + i, 1, atl, bos, "Above the Break 3", i < 1, True) for i in range(2)),
        # Liga: Miami cede 0 de 4 no aro, Boston 3 de 4 (Boston é a defesa mais permissiva no aro).
        *(_shot(20 + i, 2, "Chicago Bulls", "Miami Heat", "Restricted Area", False, False) for i in range(4)),
    ]
    upsert_player_shots(pd.DataFrame(shots), store.DEFAULT_DB_PATH)
    # Box de Atlanta x Boston: cada um dos 3 de Atlanta converte 5 lances livres; os de Boston, 3.
    with sqlite3.connect(store.DEFAULT_DB_PATH) as db:
        db.execute("UPDATE player_game_stats SET fta = 6, ftm = CASE team WHEN 'AAA' THEN 5 ELSE 3 END")
        for old, new in (("AAA", "ATL"), ("BBB", "BOS")):
            db.execute("UPDATE player_game_stats SET team = ? WHERE team = ?", (new, old))
            db.execute("UPDATE player_game_stats SET opponent = ? WHERE opponent = ?", (new, old))

    # Amostra de 4 arremessos cedidos: abaixo do mínimo padrão, a defesa fica sem posição.
    zone = client.get("/api/players/1/shots", params={"opponent": "BOS"}).json()["zones"][0]
    assert zone.get("rank") is None
    monkeypatch.setattr("src.shot_features.MIN_DEFENSE_ATTEMPTS", 4)
    main.service._CACHE.clear()
    data = client.get("/api/players/1/shots", params={"opponent": "BOS"}).json()
    zones = {z["shot_zone_basic"]: z for z in data["zones"]}
    assert data["attempts"] == 6 and data["opponent"] == "BOS"
    rim = zones["Restricted Area"]
    assert (rim["attempts"], rim["makes"], rim["points"]) == (4, 3, 6)
    assert rim["fg_pct"] == pytest.approx(0.75) and rim["frequency"] == pytest.approx(4 / 6)
    # Por jogo: 2 pontos no aro, 1 de três e 5 de lance livre.
    assert rim["points_share"] == pytest.approx(2 / 8)
    assert rim["league_fg_pct"] == pytest.approx(3 / 8)  # 8 tentativas no aro na base, 3 certas
    assert (rim["rank"], rim["teams"]) == (1, 2)
    # Aro: Boston cede 6 pontos em 3 jogos (2,0) e a liga 6 em 6 (1,0): +100%, encolhido por 3/(3 + 20).
    assert rim["points_per_game_against"] == pytest.approx(2.0)
    assert rim["defense_index"] == pytest.approx(3 / 23)
    assert rim["matchup_points"] == pytest.approx(6 / 3 * 3 / 23)  # 2 pontos por jogo do jogador no aro
    # Lances livres: Boston cede 15 por jogo e a liga 12 (+25%), encolhido por 20/(20 + 20).
    free = data["free_throws"]
    assert (free["makes"], free["attempts"], free["rank"], free["teams"]) == (100, 120, 1, 2)
    assert free["fg_pct"] == pytest.approx(5 / 6) and free["league_fg_pct"] == pytest.approx(8 / 12)
    assert (free["points_share"], free["points_per_game_against"]) == pytest.approx((5 / 8, 15.0))
    assert free["matchup_points"] == pytest.approx(5 * 0.25 / 2)
    # Total = aro + lances livres; na zona de três a defesa não tem amostra.
    assert data["matchup_total"] == pytest.approx(rim["matchup_points"] + free["matchup_points"])
    assert zones["Above the Break 3"]["matchup_points"] is None
    assert zones["Above the Break 3"]["points"] == 3
    # Sem adversário válido não há colunas de defesa; jogador sem arremessos devolve vazio.
    unknown = client.get("/api/players/1/shots", params={"opponent": "XXX"}).json()
    assert "rank" not in unknown["zones"][0] and unknown["matchup_total"] is None
    assert "rank" not in unknown["free_throws"]
    assert client.get("/api/players/999/shots").json()["zones"] == []
