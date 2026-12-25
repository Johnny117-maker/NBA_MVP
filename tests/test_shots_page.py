import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from src.betting.markets import load_market_history
from src.nba_teams import TEAM_ABBREVIATION_TO_NAME
from src.shot_features import defense_reference, player_matchup
from src.shot_storage import read_player_shots, read_shots_for_zone_reference


def test_shots_page_loads_without_exceptions(app_db):
    app = AppTest.from_file("../pages/4_Mapa_Arremessos.py")
    app.run(timeout=60)
    assert not app.exception


def test_shots_page_switching_player_does_not_raise(app_db):
    app = AppTest.from_file("../pages/4_Mapa_Arremessos.py")
    app.run(timeout=60)
    assert not app.exception

    player_select = next(s for s in app.selectbox if s.label == "Jogador")
    options = player_select.options
    if len(options) > 1:
        player_select.set_value(options[1]).run(timeout=60)
        assert not app.exception


def test_shots_page_comparison_modes_do_not_raise(app_db):
    # Cada modo troca de ramo condicional e cria widgets diferentes (ex.: os
    # seletores de temporada só existem no modo "Duas temporadas") — uma
    # instância nova de `AppTest` por modo evita que o driver de teste tente
    # reconciliar o estado de um widget que não existe mais na árvore atual
    # (peculiaridade do `AppTest`, não afeta um usuário real no navegador).
    comparison_mode = next(
        r
        for r in AppTest.from_file("../pages/4_Mapa_Arremessos.py").run(timeout=60).radio
        if r.label == "O que comparar?"
    )
    for option in comparison_mode.options:
        app = AppTest.from_file("../pages/4_Mapa_Arremessos.py")
        app.run(timeout=60)
        assert not app.exception

        mode = next(r for r in app.radio if r.label == "O que comparar?")
        mode.set_value(option).run(timeout=60)
        assert not app.exception


def test_shots_page_zone_projection_updates_without_raising(app_db):
    app = AppTest.from_file("../pages/4_Mapa_Arremessos.py")
    app.run(timeout=60)
    assert not app.exception
    next(b for b in app.button if b.label == "Carregar projeções por zona").click().run(timeout=60)
    assert not app.exception

    opponent_select = next(s for s in app.selectbox if s.label == "Próximo adversário")
    if len(opponent_select.options) > 1:
        opponent_select.set_value(opponent_select.options[1]).run(timeout=60)
        assert not app.exception

    fga_input = next(n for n in app.number_input if n.label == "Arremessos de quadra previstos (FGA)")
    fga_input.set_value(15.0).run(timeout=60)
    assert not app.exception
    assert any(m.label == "Pontos de bola-de-quadra esperados" for m in app.metric)


def test_shots_page_matchup_uses_shared_calculation_and_only_the_season(app_db, monkeypatch):
    monkeypatch.setattr("src.shot_features.MIN_DEFENSE_ATTEMPTS", 1)  # base sintética pequena
    st.cache_resource.clear()  # outra página de teste pode ter guardado a referência com o mínimo padrão
    app = AppTest.from_file("../pages/4_Mapa_Arremessos.py").run(timeout=60)
    mode = next(r for r in app.radio if r.label == "O que comparar?")
    mode.set_value("Contra um adversário específico").run(timeout=60)
    st.cache_resource.clear()
    assert not app.exception

    chosen = {s.label: s.value for s in app.selectbox}
    shots, history = read_shots_for_zone_reference(app_db), load_market_history(app_db)
    assert shots["season"].nunique() > 1  # senão o teste não veria temporadas misturadas
    shots, history = (frame.loc[frame["season"].eq(chosen["Temporada"])] for frame in (shots, history))
    player_id = shots.loc[shots["player_name"].eq(chosen["Jogador"]), "player_id"].iloc[0]
    player = read_player_shots(app_db, player_id=player_id)
    code = next(c for c, name in TEAM_ABBREVIATION_TO_NAME.items() if name == chosen["Adversário"])
    expected = player_matchup(
        player.loc[player["season"].eq(chosen["Temporada"])],
        history.loc[history["player_id"].eq(player_id)],
        defense_reference(shots, history),
        code,
    )

    table = next(d.value for d in app.dataframe if "Efeito" in d.value.columns)
    zones = expected["zones"]
    assert list(table["Tentativas"][: len(zones)]) == list(zones["attempts"])
    assert table[f"{code} cede por jogo"][: len(zones)].tolist() == pytest.approx(
        zones["points_per_game_against"].tolist(), nan_ok=True
    )
    total = next(m.value for m in app.metric if m.label.startswith("Efeito somado da defesa"))
    assert total == f"{expected['total']:+.1f} pts por jogo"


def test_matchup_without_box_scores_has_no_free_throws(app_db):
    shots, empty = read_shots_for_zone_reference(app_db), load_market_history(app_db).iloc[:0]
    matchup = player_matchup(shots, empty, defense_reference(shots, empty), "BOS")
    assert matchup["free_throws"] is None and len(matchup["zones"])
