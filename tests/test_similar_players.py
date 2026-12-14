"""Jogadores semelhantes: distância no perfil, linha mais cotada e produção contra o adversário."""

from __future__ import annotations

import sqlite3

import pandas as pd
import pytest

from src.similar_players import main_lines, player_vectors, similar_players, versus_opponent
from tests.test_api import client  # noqa: F401  (fixture: banco temporário e segredos isolados)

SEASON = "2026-27"


def _history() -> pd.DataFrame:
    # 1 e 2 quase iguais (pontuadores), 3 pivô, 4 armador, 5 reserva com 12 min (fora do corte).
    profiles = {
        1: dict(pts=28, reb=5, ast=6, fg3a=9, fga=20, fta=7, stl=1, blk=0, tov=3, minutes=35),
        2: dict(pts=27, reb=5, ast=6, fg3a=8, fga=20, fta=6, stl=1, blk=0, tov=3, minutes=34),
        3: dict(pts=14, reb=12, ast=2, fg3a=0, fga=10, fta=4, stl=1, blk=2, tov=2, minutes=30),
        4: dict(pts=12, reb=3, ast=9, fg3a=4, fga=10, fta=2, stl=2, blk=0, tov=3, minutes=31),
        5: dict(pts=4, reb=2, ast=1, fg3a=1, fga=4, fta=1, stl=0, blk=0, tov=1, minutes=12),
    }
    rows = []
    for game in range(12):
        for pid, stats in profiles.items():
            opponent = "BOS" if game in (3, 7) else "MIA"
            day = (pd.Timestamp("2026-11-01") + pd.Timedelta(days=game)).strftime("%Y-%m-%d")
            value = stats["pts"] + (game % 3 - 1)  # pequena variação em torno da média
            row = dict(stats, pts=value)
            ids = dict(player_id=pid, player_name=f"P{pid}", team="T", opponent=opponent, game_date=day)
            rows.append(row | ids)
    return pd.DataFrame(rows).assign(season=SEASON)


def test_mais_parecido_vem_primeiro_e_reserva_fica_fora():
    vectors = player_vectors(_history(), SEASON)
    assert 5 not in vectors.index  # 12 min por jogo: abaixo do mínimo de 15
    result = similar_players(vectors, 1, n=3)
    assert list(result.index)[0] == 2
    assert result["similarity"].iloc[0] == pytest.approx(1.0)  # mais perto que todos os outros elegíveis
    assert result["distance"].is_monotonic_increasing
    assert 1 not in result.index
    assert similar_players(vectors, 99).empty


def test_reserva_entra_quando_e_o_jogador_pedido():
    vectors = player_vectors(_history(), SEASON, include=5)
    assert 5 in vectors.index and not similar_players(vectors, 5).empty


def test_linha_mais_cotada_e_resultado_contra_o_adversario(tmp_path):
    path = tmp_path / "predictions.sqlite"
    with sqlite3.connect(path) as connection:
        connection.execute(
            "CREATE TABLE predictions"
            " (game_date TEXT, player_id INTEGER, market TEXT, line REAL, line_source TEXT)"
        )
        connection.executemany(
            "INSERT INTO predictions VALUES (?,?,?,?,?)",
            [
                ("2026-11-04", 2, "pts", 26.5, "Casa: A"),
                ("2026-11-04", 2, "pts", 26.5, "Casa: B"),
                ("2026-11-04", 2, "pts", 27.5, "Casa: C"),
                ("2026-11-04", 2, "pts", 20.5, "Referência estatística da plataforma (sem casa)"),
                ("2026-11-08", 2, "pts", 27.0, "Casa: A"),
            ],
        )
    lines = main_lines(path, "pts")
    assert lines.set_index("game_date")["line"].to_dict() == {"2026-11-04": 26.5, "2026-11-08": 27.0}
    assert main_lines(tmp_path / "nao-existe.sqlite", "pts").empty

    history = _history()
    similar = similar_players(player_vectors(history, SEASON), 1, n=1)
    games = versus_opponent(history, similar, "BOS", "pts", SEASON, lines)
    assert list(games["game_date"]) == ["2026-11-08", "2026-11-04"]
    # Jogador 2, média própria 27: 08/11 fez 27 contra 27,0 (Push); 04/11 fez 26 contra 26,5 (Under).
    assert list(games["value"]) == [27, 26]
    assert list(games["side"]) == ["Push", "Under"]
    assert games["diff_pct"].tolist() == pytest.approx([0.0, 26 / 27 - 1])
    no_lines = versus_opponent(history, similar, "BOS", "pts", SEASON)
    assert no_lines["side"].isna().all() and no_lines["line"].isna().all()


def test_rota_de_semelhantes(client):  # noqa: F811
    data = client.get("/api/players/1/similar", params={"market": "pts", "opponent": "BBB"}).json()
    assert {"season", "market", "opponent", "players", "versus", "summary"} <= set(data)
    for row in data["players"]:
        assert {"player_id", "player_name", "team", "similarity", "market_mean", "market_last5"} <= set(row)
        assert 0 <= row["similarity"] <= 1 and row["player_id"] != 1
    assert data["summary"]["games"] == len(data["versus"])
    assert client.get("/api/players/1/similar", params={"market": "xyz"}).status_code == 422
    assert client.get("/api/players/999/similar").status_code == 404


def test_rota_de_play_types_e_posicao(client):  # noqa: F811
    from src import store
    from src.history_store import history_root
    from src.play_types import PLAY_TYPE_COLUMNS
    from src.play_types import store as store_play_types

    def row(kind, play_type, player_id, team, possessions, points):
        return dict(
            season=SEASON, kind=kind, play_type=play_type, player_id=player_id, player_name=None,
            team_id=None, team=team, games=10, possessions=possessions, points=points,
            ppp=points / possessions, frequency=0.2, percentile=0.5,
        )  # fmt: skip

    frame = pd.DataFrame(
        [
            row("player_offense", "Isolation", 1, "AAA", 50, 60),
            row("player_offense", "Spotup", 1, "AAA", 40, 40),
            row("team_defense", "Isolation", None, "BBB", 100, 110),
            row("team_defense", "Isolation", None, "CCC", 100, 90),
            row("team_defense", "Spotup", None, "BBB", 10, 20),  # abaixo do mínimo de posses: sem posição
        ]
    )[PLAY_TYPE_COLUMNS]
    positions = pd.DataFrame([{"player_id": 2, "player_name": "Jogador 2", "team": "AAA", "position": "G"}])
    root = history_root(store.DEFAULT_DB_PATH)
    store_play_types({"play_types": frame, "positions": positions}, SEASON, root)

    data = client.get("/api/players/1/play-types", params={"opponent": "BBB"}).json()
    rows = {r["play_type"]: r for r in data["play_types"]}
    assert [r["play_type"] for r in data["play_types"]] == ["Isolation", "Spotup"]  # ordem por pontos
    assert rows["Isolation"]["points_per_game"] == pytest.approx(6.0)
    assert rows["Isolation"]["points_share"] == pytest.approx(0.6)
    assert (rows["Isolation"]["opp_rank"], rows["Isolation"]["opp_teams"]) == (1, 2)  # BBB cede 1,10 > 0,90
    assert rows["Spotup"].get("opp_rank") is None
    assert rows["Isolation"]["label"] == "Isolação" and data["opponent"] == "BBB"
    assert client.get("/api/players/4/play-types").json()["play_types"] == []
    assert client.get("/api/players/999/play-types").status_code == 404

    similar = client.get("/api/players/1/similar").json()["players"]
    assert {p["player_id"]: p.get("position") for p in similar}.get(2) in ("G", None)
