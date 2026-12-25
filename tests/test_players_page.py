import shutil

import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from src.betting import service
from src.live_store import save_live_games, set_state
from src.live_types import LiveGame
from src.nba_schedule import SCHEDULE_COLUMNS
from src.store import read_player_games
from src.ui.players_projection import _chance_above


def test_players_page_loads_without_exceptions(app_db):
    app = AppTest.from_file("../pages/1_Jogadores.py")
    app.run(timeout=90)
    assert not app.exception


def test_profile_tab_filters_do_not_raise_and_narrow_the_game_count(app_db):
    app = AppTest.from_file("../pages/1_Jogadores.py")
    app.run(timeout=90)
    assert not app.exception

    profile_tab = app.tabs[1]
    games_before = int(next(m for m in profile_tab.get("metric") if m.label == "Jogos").value)

    home_away = next(s for s in profile_tab.get("selectbox") if s.label == "Casa/Fora")
    home_away.set_value("Casa").run(timeout=90)
    assert not app.exception

    profile_tab = app.tabs[1]
    games_after = int(next(m for m in profile_tab.get("metric") if m.label == "Jogos").value)
    assert games_after <= games_before


def test_profile_tab_shows_a_warning_when_filters_match_no_games(app_db):
    app = AppTest.from_file("../pages/1_Jogadores.py")
    app.run(timeout=90)
    assert not app.exception

    profile_tab = app.tabs[1]
    min_minutes = next(n for n in profile_tab.get("number_input") if n.label == "Minutos mínimos")
    min_minutes.set_value(48).run(timeout=90)
    assert not app.exception

    warnings = [w.value for w in app.tabs[1].get("warning")]
    assert any("Nenhum jogo encontrado" in message for message in warnings)


def test_player_search_filters_ranking_and_does_not_train_projections(app_db, monkeypatch):
    def unexpected_training(*args, **kwargs):
        raise AssertionError("A abertura da página não deve preparar projeções.")

    monkeypatch.setattr("src.player_model.train_player_models", unexpected_training)
    app = AppTest.from_file("../pages/1_Jogadores.py").run(timeout=30)
    assert not app.exception
    search = next(field for field in app.text_input if field.label == "Buscar jogador")
    search.set_value("JOGADOR INEXISTENTE XYZ").run(timeout=30)
    assert not app.exception
    assert app.tabs[0].get("dataframe")[0].value.empty
    assert any(button.label == "Carregar projeções" for button in app.button)


def test_chance_above_reads_the_site_grid():
    over = [0.9, 0.6, 0.2]  # P(> 0,5), P(> 1,5), P(> 2,5)
    chances = {value: _chance_above(over, value) for value in (-0.5, 0.5, 1, 1.5, 2.5, 3.5)}
    assert chances == {-0.5: 1.0, 0.5: 0.9, 1: 0.6, 1.5: 0.6, 2.5: 0.2, 3.5: 0.0}


@pytest.fixture
def scheduled_game(app_db, monkeypatch, tmp_path):
    """BOS @ NYK hoje, com projeção do modelo do site só para os pontos do primeiro jogador da lista."""
    st.cache_data.clear()
    db = tmp_path / "nba.db"
    shutil.copy2(app_db, db)
    monkeypatch.setattr("src.store.DEFAULT_DB_PATH", db)
    today = service.today_et()
    row = dict.fromkeys(SCHEDULE_COLUMNS) | {
        "game_id": "TEST1",
        "game_date": pd.Timestamp(today),
        "game_datetime_utc": pd.Timestamp.now(tz="UTC") + pd.Timedelta(3, unit="h"),
        "game_status": 1,
        "home_team_tricode": "NYK",
        "home_team_name": "New York Knicks",
        "away_team_tricode": "BOS",
        "away_team_name": "Boston Celtics",
    }
    monkeypatch.setattr("src.nba_schedule.fetch_nba_schedule", lambda **kwargs: pd.DataFrame([row]))
    day = today.isoformat()
    save_live_games(db, [LiveGame("1", "ESPN", day, "2026-27", "NYK", "BOS", "pre", f"{day}T12:00:00+00:00")])
    over = [round(1 - (k + 1) / 60, 4) for k in range(59)]

    def project(player_id):
        item = {"mean": 33.3, "low": 20.0, "high": 45.0, "over": over, "team": "BOS"}
        set_state(db, f"{service.ML_STATE_PREFIX}{day}", {"players": {f"{player_id}|pts": item}})

    yield db, today, project
    st.cache_data.clear()


def test_scheduled_projections_require_the_real_matchup(scheduled_game):
    db, today, project = scheduled_game
    project(7)

    def found(day=today, player=7, team="BOS", opponent="New York Knicks", is_home=False):
        return list(service.scheduled_projections(db, day, player, team, opponent, is_home))

    assert found() == ["pts"]
    assert found(is_home=True) == found(opponent="Miami Heat") == found(opponent=None) == []
    assert found(player=8) == []
    assert found(day=today + pd.Timedelta(1, unit="D")) == []
    assert found(team="NYK", opponent="BOS", is_home=True) == []  # projetado pelo BOS


def test_projection_tab_uses_the_site_model_only_for_the_scheduled_game(scheduled_game):
    db, _, project = scheduled_game
    app = AppTest.from_file("../pages/1_Jogadores.py").run(timeout=90)
    app.button(key="player_projections_enabled_real_activate").click().run(timeout=90)
    label = app.selectbox(key="projection_player_select_real").value
    games = read_player_games(db)
    player_id = int(games.loc[games["player_name"].eq(label.split(" (")[0]), "player_id"].iloc[0])
    project(player_id)
    app.selectbox(key=f"next_game_team_real_{player_id}").set_value("BOS").run(timeout=90)
    assert not app.exception

    def metric(name):
        return next(m.value for m in app.tabs[3].metric if m.label == name)

    def site_note():
        return any("modelo do site para este jogo, com os" in c.value for c in app.tabs[3].caption)

    assert metric("Pontos") == "33.3" and site_note()
    assert (metric("Over 33.5"), metric("Under 33.5")) == ("43%", "57%")  # grade do site, não a normal
    assert metric("Pontos — modelo direto") != "33.3"

    app.radio(key=f"projection_home_real_{player_id}_BOS").set_value("Casa").run(timeout=90)
    assert not app.exception
    assert metric("Pontos") == metric("Pontos — modelo direto") and not site_note()
