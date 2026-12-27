import math
import sqlite3

import numpy as np
import pandas as pd
import pytest

from src.betting import grading, tracker
from src.betting.markets import add_market_columns, player_market_prior, player_profile, side_probabilities
from src.betting.odds import (
    bookmaker_margin,
    edge,
    expected_value,
    implied_probability,
    no_vig_probabilities,
)
from src.betting.odds_feed import parse_game_odds, parse_prop_odds
from src.betting.parlay import Leg, analyze_parlay, joint_probability
from src.betting.service import game_side_probability
from src.betting.team_ratings import rest_days, team_game_table, team_summary


# ------------------------------------------------------------------ odds
def test_exemplo_do_enunciado_bate_com_as_formulas():
    # Linha 24,5, P(over)=68%, odd 1,85 → implícita 54,05%, edge 13,95 p.p., EV 25,8%.
    assert implied_probability(1.85) == pytest.approx(0.5405, abs=1e-4)
    assert edge(0.68, 1.85) == pytest.approx(0.1395, abs=1e-4)
    assert expected_value(0.68, 1.85) == pytest.approx(0.258, abs=1e-4)


def test_ev_com_empate_devolve_a_aposta():
    # 50% ganha, 20% empata, 30% perde, odd 2: 0,5×1 − 0,3 = 0,2.
    assert expected_value(0.5, 2.0, push_probability=0.2) == pytest.approx(0.2)


def test_margem_e_probabilidade_sem_margem():
    assert bookmaker_margin(1.91, 1.91) == pytest.approx(2 / 1.91 - 1)
    fair = no_vig_probabilities(1.5, 2.6)
    assert sum(fair) == pytest.approx(1.0)
    assert fair[0] > fair[1]


@pytest.mark.parametrize("odds", [1.0, 0.5, float("nan"), -2])
def test_odd_invalida_e_recusada(odds):
    with pytest.raises(ValueError):
        implied_probability(odds)


def test_probabilidade_invalida_e_recusada():
    with pytest.raises(ValueError):
        expected_value(1.2, 2.0)
    with pytest.raises(ValueError):
        expected_value(0.7, 2.0, push_probability=0.5)


# ------------------------------------------------------------------ classificação
def _ctx(**overrides):
    base = dict(season_games=20, history_games=40, coefficient_of_variation=0.3)
    base.update(overrides)
    return grading.Context(**base)


def test_sem_odd_nunca_passa_de_sem_vantagem():
    result = grading.assess(0.9, None, None, _ctx())
    assert result.grade == grading.NO_EDGE
    assert "Sem odd" in result.reasons[0]


def test_probabilidade_alta_com_ev_negativo_e_evitar():
    # 80% de acerto a odd 1,15 → EV −8%: alta probabilidade não é oportunidade.
    p, odds = 0.80, 1.15
    result = grading.assess(p, expected_value(p, odds), edge(p, odds), _ctx())
    assert result.grade == grading.AVOID


def test_excelente_exige_valor_confianca_e_contexto_limpo():
    p, odds = 0.60, 1.95  # EV +17%, edge 8,7 p.p.
    assert grading.assess(p, expected_value(p, odds), edge(p, odds), _ctx()).grade == grading.EXCELLENT
    duvida = grading.assess(p, expected_value(p, odds), edge(p, odds), _ctx(injury_status="Questionável"))
    assert duvida.grade == grading.MODERATE
    assert any("não confirmada" in r for r in duvida.risks)
    moved = grading.assess(p, expected_value(p, odds), edge(p, odds), _ctx(line_moved=True))
    assert moved.grade == grading.MODERATE


def test_edge_suspeito_e_rebaixado():
    p, odds = 0.80, 1.90  # edge 27 p.p.
    result = grading.assess(p, expected_value(p, odds), edge(p, odds), _ctx())
    assert result.grade == grading.MODERATE
    assert any("15 p.p." in r for r in result.risks)


def test_divergencia_grande_do_mercado_nao_e_oportunidade():
    # Caso real: linha de cauda a 3,15 (mercado sem margem ~30%), modelo em 45%: EV +43%.
    p, odds = 0.454, 3.15
    result = grading.assess(p, expected_value(p, odds), edge(p, odds), _ctx(), market_probability=0.298)
    assert result.grade == grading.NO_EDGE
    assert any("acima do mercado" in r for r in result.risks)
    # Divergência pequena continua podendo ser oportunidade.
    p, odds = 0.60, 1.95
    near = grading.assess(p, expected_value(p, odds), edge(p, odds), _ctx(), market_probability=0.53)
    assert near.grade == grading.EXCELLENT


def test_linha_de_cauda_fora_da_faixa_validada():
    p, odds = 0.40, 3.05  # mercado ~31%: divergência < 8 p.p., mas faixa nunca validada
    kwargs = dict(market_probability=0.31, validated_range=grading.PROP_VALIDATED_RANGE)
    result = grading.assess(p, expected_value(p, odds), edge(p, odds), _ctx(), **kwargs)
    assert result.grade == grading.NO_EDGE
    assert any("cauda" in r for r in result.risks)


def test_modelo_acima_de_70_por_cento_nao_vira_palpite():
    p, odds = 0.72, 1.6  # mercado 0,64 (dentro da faixa), divergência < 8 p.p., EV +15%
    kwargs = dict(market_probability=0.64, validated_range=grading.PROP_VALIDATED_RANGE)
    result = grading.assess(p, expected_value(p, odds), edge(p, odds), _ctx(), **kwargs)
    assert result.grade == grading.NO_EDGE and any("70%" in r for r in result.risks)
    times = grading.assess(p, expected_value(p, odds), edge(p, odds), _ctx(), market_probability=0.64)
    assert times.grade != grading.NO_EDGE  # sem faixa de props (times): regra não se aplica


def test_jogador_fora_e_evitar_mesmo_com_valor():
    p, odds = 0.6, 2.0
    assert (
        grading.assess(p, expected_value(p, odds), edge(p, odds), _ctx(injury_status="Fora")).grade
        == grading.AVOID
    )


def test_regras_que_tiram_das_indicacoes_do_dia():
    assert grading.hard_excluded(_ctx(), "Under", 19.0, 17.5)  # Under com projeção acima da linha
    assert not grading.hard_excluded(_ctx(), "Under", 16.0, 17.5)
    assert grading.hard_excluded(_ctx(injury_status="Fora"), "Over", 19.0, 17.5)
    assert grading.hard_excluded(_ctx(season_games=4), "Over", 19.0, 17.5)
    for doubt in ("Questionável", "Improvável", "Dia a dia", "Não classificado"):
        assert grading.hard_excluded(_ctx(injury_status=doubt), "Over", 19.0, 17.5)
    assert not grading.hard_excluded(_ctx(injury_status="Provável"), "Over", 19.0, 17.5)
    assert grading.hard_excluded(_ctx(quote_age_minutes=121), "Over", 19.0, 17.5)
    assert not grading.hard_excluded(_ctx(quote_age_minutes=120), "Over", 19.0, 17.5)
    # Só para jogador: boletim válido.
    no_bulletin = _ctx(injury_bulletin_ok=False)
    assert grading.prop_excluded(no_bulletin, "Over", 19.0, 17.5)
    assert not grading.hard_excluded(no_bulletin, "Over", 230.0, 220.5)  # total de jogo segue o mercado
    assert not grading.prop_excluded(_ctx(), "Over", 19.0, 17.5)
    assert grading.prop_excluded(_ctx(), "Under", 19.0, 17.5)
    # EV negativo dá "Evitar aposta", mas não tira da lista: a indicação é pela chance de acerto.
    p, odds = 0.6, 1.5
    assert grading.assess(p, expected_value(p, odds), edge(p, odds), _ctx()).grade == grading.AVOID
    assert not grading.hard_excluded(_ctx(), "Over", 19.0, 17.5)


def _pick(player_id, market, hit, eligible=True, side="Over", line=17.5, game_key="g1", odds=2.1):
    return dict(
        odds=odds,
        game_key=game_key,
        player_id=player_id,
        market=market,
        side=side,
        line=line,
        hit_probability=hit,
        top_pick_eligible=eligible,
        grade=grading.NO_EDGE,
    )


def test_indicacoes_uma_por_jogador_tres_por_jogo_e_no_maximo_dez():
    cards = [
        _pick(1, "pts", 0.70, line=15.5),
        _pick(1, "pts", 0.65, line=17.5),  # linha alternativa do mesmo prop
        _pick(1, "pts", 0.60, side="Under"),
        _pick(1, "reb", 0.62),  # mesmo jogador, outro mercado
        _pick(2, "pts", 0.99, eligible=False),  # jogador fora, Under contra a projeção...
        _pick(None, "moneyline", 0.90, game_key="g3", odds=1.12),  # favorito abaixo da odd mínima
        _pick(3, "pts", 0.72, game_key="g4", odds=1.36),  # maior chance, mas empata só com 73,5%
        _pick(4, "pts", 0.50, game_key="g5", odds=2.0),  # no empate exato também não entra
        _pick(None, "total", 0.55, side="Over", game_key="g2"),
        _pick(None, "total", 0.54, side="Under", game_key="g2"),  # outro lado do mesmo jogo
    ]
    picks = grading.select_top_picks(cards)
    assert [(c["player_id"], c["market"], c["hit_probability"]) for c in picks] == [
        (1, "pts", 0.70),
        (None, "total", 0.55),
    ]
    same_game = [_pick(i, "pts", 0.5 + i / 100) for i in range(5)] + [_pick(9, "pts", 0.5, game_key="g2")]
    assert [c["player_id"] for c in grading.select_top_picks(same_game)] == [4, 3, 2, 9]
    many = [_pick(i, "pts", 0.5 + i / 100, game_key=f"g{i}") for i in range(15)]
    top = grading.select_top_picks(many)
    assert len(top) == grading.MAX_TOP_PICKS == 10
    assert [c["player_id"] for c in top] == list(range(14, 4, -1))


def test_chance_de_acerto_em_mercado_de_jogo_e_so_o_mercado():
    from src.betting.service import _game_card
    from src.live_types import LiveGame

    game = LiveGame("x", "teste", "2026-12-25", "2026-27", "HOM", "AWY", "pre", "2026-12-25T00:00Z")
    projection = dict(
        home_win_probability=0.8,
        away_win_probability=0.2,
        margin=6.0,
        total=220.0,
        margin_sigma=12.0,
        total_sigma=15.0,
    )
    quote = dict(
        market="total", team="HOM", side="Over", line=210.5, odds=1.9, bookmaker="Casa", fair_probability=0.48
    )
    card = _game_card(game, projection, quote, _ctx(), None)
    assert card["probability"] > 0.7 and card["hit_probability"] == 0.48
    no_fair = _game_card(game, projection, quote | {"fair_probability": None}, _ctx(), None)
    assert no_fair["hit_probability"] == pytest.approx(1 / 1.9 / 1.047)  # sem o outro lado: margem típica
    under = _game_card(game, projection, quote | {"side": "Under"}, _ctx(), None)
    assert not under["top_pick_eligible"]  # total projetado 220 acima da linha


def test_confianca_estatistica_nao_e_probabilidade():
    assert grading.statistical_confidence(_ctx(season_games=3)) == "Baixa"
    assert grading.statistical_confidence(_ctx()) == "Alta"
    assert grading.statistical_confidence(_ctx(season_games=10)) == "Média"


# ------------------------------------------------------------------ mercados
def test_lados_somam_um_e_linha_quebrada_nao_tem_empate():
    probs = side_probabilities(22.0, 8.0, 21.5)
    assert probs["over"] + probs["under"] + probs["push"] == pytest.approx(1.0)
    assert probs["push"] == pytest.approx(0.0, abs=1e-12)
    inteira = side_probabilities(22.0, 8.0, 22.0)
    assert inteira["push"] > 0
    assert probs["low"] < 22 < probs["high"]


def _player_history(n=20, season="2026-27", start="2026-10-20"):
    dates = pd.date_range(start, periods=n, freq="2D")
    rng = np.random.default_rng(1)
    frame = pd.DataFrame(
        {
            "game_id": [f"g{i}" for i in range(n)],
            "player_id": 7,
            "player_name": "Teste",
            "team": "AAA",
            "opponent": ["BBB" if i % 2 else "CCC" for i in range(n)],
            "game_date": dates,
            "season": season,
            "minutes": 32.0,
            "pts": rng.poisson(20, n).astype(float),
            "reb": rng.poisson(6, n).astype(float),
            "ast": rng.poisson(5, n).astype(float),
        }
    )
    return add_market_columns(frame)


def test_prior_usa_so_jogos_anteriores():
    history = _player_history()
    cutoff = history["game_date"].iloc[10]
    prior = player_market_prior(history, "pts", "2026-27", cutoff)
    future = history.copy()
    future.loc[future["game_date"] >= cutoff, "pts"] = 999
    assert player_market_prior(future, "pts", "2026-27", cutoff) == prior
    assert prior["season_games"] == 10


def test_pra_e_a_soma_dos_tres():
    history = _player_history()
    assert (history["pra"] == history["pts"] + history["reb"] + history["ast"]).all()


def test_perfil_tem_medias_e_confronto():
    profile = player_profile(_player_history(), "pts", opponent="BBB")
    assert profile["season_games"] == 20
    assert profile["vs_opponent_games"] == 10
    assert len(profile["recent"]) == 15
    assert 0 <= profile["consistency"] <= 1


# ------------------------------------------------------------------ times
def _box(game_id, date, home, away, home_pts, away_pts):
    rows = []
    for team, opp, pts, is_home in ((home, away, home_pts, 1), (away, home, away_pts, 0)):
        rows.append(
            dict(
                game_id=game_id,
                game_date=pd.Timestamp(date),
                season="2026-27",
                team=team,
                opponent=opp,
                is_home=is_home,
                pts=pts,
                fga=85,
                fta=20,
                oreb=10,
                tov=13,
                minutes=240,
            )
        )
    return rows


def test_tabela_de_times_calcula_posses_e_ratings():
    rows = _box("1", "2026-11-01", "AAA", "BBB", 110, 100) + _box("2", "2026-11-02", "BBB", "AAA", 120, 90)
    table = team_game_table(pd.DataFrame(rows))
    poss = 85 - 10 + 13 + 0.44 * 20
    first = table.loc[(table.game_id == "1") & (table.team == "AAA")].iloc[0]
    assert first["poss"] == pytest.approx(poss)
    assert first["ortg"] == pytest.approx(100 * 110 / poss)
    assert first["pace"] == pytest.approx(poss)
    summary = team_summary(table).set_index("team")
    assert summary.loc["AAA", "record"] == "1-1"
    assert rest_days(table, "AAA", pd.Timestamp("2026-11-03")) == 1


# ------------------------------------------------------------------ jogo
def test_probabilidades_de_mercados_de_jogo():
    projection = dict(
        home_win_probability=0.7,
        away_win_probability=0.3,
        margin=6.0,
        total=220.0,
        margin_sigma=12.0,
        total_sigma=15.0,
    )
    assert game_side_probability(projection, {"market": "moneyline", "team": "HOM"}, "HOM") == 0.7
    # Visitante +6: cobre se margem do visitante + 6 > 0 → exatamente 50% com margem projetada −6.
    away = game_side_probability(projection, {"market": "spread", "team": "AWY", "line": 6.0}, "HOM")
    assert away == pytest.approx(0.5)
    over = game_side_probability(
        projection, {"market": "total", "team": "HOM", "side": "Over", "line": 220.0}, "HOM"
    )
    assert over == pytest.approx(0.5)


# ------------------------------------------------------------------ múltiplas
def test_independentes_multiplicam():
    assert joint_probability([0.5, 0.6], np.eye(2)) == pytest.approx(0.3)


def test_correlacao_positiva_aumenta_a_probabilidade_conjunta():
    corr = np.array([[1.0, 0.6], [0.6, 1.0]])
    assert joint_probability([0.5, 0.5], corr) > 0.25 + 0.05


def _history_two_players(n=40):
    rng = np.random.default_rng(3)
    base = rng.normal(0, 5, n)
    rows = []
    for i in range(n):
        rows.append(dict(game_id=f"g{i}", player_id=1, pts=20 + base[i], reb=8 + 0.4 * base[i]))
        rows.append(dict(game_id=f"g{i}", player_id=2, pts=15 + base[i] + rng.normal(0, 1), reb=5.0))
    frame = pd.DataFrame(rows)
    frame["pr"] = frame["pts"] + frame["reb"]
    return frame


def test_multipla_detecta_correlacao_e_redundancia():
    history = _history_two_players()
    legs = [
        Leg("a", "G1", 0.55, 1.9, "player", "pts", "Over", player_id=1, label="A pontos"),
        Leg("b", "G1", 0.55, 1.9, "player", "pts", "Over", player_id=2, label="B pontos"),
        Leg("c", "G2", 0.55, 1.9, "player", "pts", "Over", player_id=1, label="A outro jogo"),
    ]
    result = analyze_parlay(legs, history, pd.DataFrame(columns=["game_id", "team", "pts", "opp_pts"]))
    same_game = next(p for p in result["pairs"] if {p["a"], p["b"]} == {"a", "b"})
    assert same_game["rho"] > 0.7
    assert result["joint_probability"] > result["independent_probability"]
    assert result["redundancies"]
    assert result["risk"] == "Alto"
    assert result["combined_odds"] == pytest.approx(1.9**3)
    # Jogos diferentes não entram na matriz como correlacionados.
    assert all({p["a"], p["b"]} != {"a", "c"} for p in result["pairs"])


def _game_leg(id_, market, side, line=None, team="BOS", probability=0.5):
    return Leg(id_, "G", probability, 1.9, "game", market, side, team=team, label=id_, line=line)


def _team_games(n=31):
    margins = np.random.default_rng(5).normal(0, 12, n).round()
    rows = [dict(game_id=f"g{i}", team="BOS", pts=110 + m, opp_pts=110.0) for i, m in enumerate(margins)]
    return pd.DataFrame(rows)


@pytest.mark.parametrize(
    "a, b",
    [
        (_game_leg("BOS vence", "moneyline", "win"), _game_leg("MIA vence", "moneyline", "win", team="MIA")),
        (
            _game_leg("MIA vence", "moneyline", "win", team="MIA"),
            _game_leg("BOS -4,5", "spread", "cover", -4.5),
        ),
        (_game_leg("Over", "total", "Over", 215.5), _game_leg("Under", "total", "Under", 215.5)),
        (_game_leg("Over", "total", "Over", 215.0), _game_leg("Under", "total", "Under", 216.0)),
        (
            Leg("Over", "G", 0.5, 1.9, "player", "pts", "Over", player_id=1, line=22.5),
            Leg("Under", "G", 0.5, 1.9, "player", "pts", "Under", player_id=1, line=20.5),
        ),
    ],
)
def test_multipla_impossivel_e_recusada(a, b):
    for legs in ([a, b], [b, a]):
        with pytest.raises(ValueError, match="não podem acertar juntas"):
            analyze_parlay(legs, _history_two_players(), _team_games())


def test_multipla_sobre_o_mesmo_numero_usa_a_chance_exata():
    def joint(a, b):
        return analyze_parlay([a, b], _history_two_players(), _team_games())

    winner = _game_leg("BOS vence", "moneyline", "win", probability=0.6)
    implied = joint(winner, _game_leg("BOS -4,5", "spread", "cover", -4.5))  # cobrir já inclui vencer
    assert implied["joint_probability"] == pytest.approx(0.5, abs=0.01) and implied["redundancies"]
    # BOS vence por 1 a 4 pontos: as duas acertam só na sobra das chances (0,6 + 0,55 − 1).
    middle = joint(winner, _game_leg("MIA +4,5", "spread", "cover", 4.5, team="MIA", probability=0.55))
    assert middle["joint_probability"] == pytest.approx(0.15, abs=0.01)


def test_multipla_sem_odd_nao_inventa_retorno():
    legs = [
        Leg("a", "G1", 0.6, None, "player", "pts", "Over", player_id=1),
        Leg("b", "G2", 0.6, 1.8, "player", "pts", "Over", player_id=2),
    ]
    result = analyze_parlay(
        legs, _history_two_players(), pd.DataFrame(columns=["game_id", "team", "pts", "opp_pts"])
    )
    assert result["combined_odds"] is None and result["expected_value"] is None
    assert result["joint_probability"] == pytest.approx(0.36)
    assert result["notes"]


def test_multipla_precisa_de_duas_selecoes():
    with pytest.raises(ValueError):
        analyze_parlay(
            [Leg("a", "G", 0.5, 2.0, "player", "pts", "Over", player_id=1)], pd.DataFrame(), pd.DataFrame()
        )


# ------------------------------------------------------------------ tracker
def test_tracker_liquida_e_calcula_metricas(tmp_path):
    path = tmp_path / "bt.sqlite"
    common = dict(
        game_date="2026-11-01",
        game_key="2026-11-01:AAA:BBB",
        matchup="BBB @ AAA",
        bet_type="player",
        market="pts",
        line=19.5,
        selection="Teste",
        player_id=7,
        team="AAA",
        probability=0.6,
        stake=10,
    )
    tracker.add_bet(path, {**common, "kind": "apostado", "side": "Over", "odds": 1.9, "expected_value": 0.14})
    tracker.add_bet(path, {**common, "kind": "simulado", "side": "Under", "odds": 2.0, "expected_value": 0.2})
    tracker.add_bet(
        path,
        {
            **common,
            "kind": "nao_apostado",
            "side": "Over",
            "odds": None,
            "expected_value": None,
            "player_id": 99,
            "selection": "Reserva",
        },
    )
    with pytest.raises(ValueError):
        tracker.add_bet(path, {**common, "kind": "apostado", "side": "Over", "odds": None})

    history = pd.DataFrame([dict(player_id=7, game_date=pd.Timestamp("2026-11-01"), pts=25.0)])
    teams = pd.DataFrame([dict(team="AAA", game_date=pd.Timestamp("2026-11-01"), pts=110, opp_pts=100)])
    assert tracker.settle_bets(path, history, teams, today="2026-11-02") == 3
    bets = tracker.list_bets(path).set_index("kind")
    assert bets.loc["apostado", "status"] == "ganha"
    assert bets.loc["apostado", "profit"] == pytest.approx(9.0)
    assert bets.loc["simulado", "profit"] == pytest.approx(-10.0)
    assert bets.loc["nao_apostado", "status"] == "anulada"  # o time jogou e o atleta não

    tracker.update_bet(path, int(bets.loc["apostado", "id"]), closing_odds=1.8)
    result = tracker.metrics(tracker.list_bets(path))
    assert result["by_kind"]["apostado"]["roi"] == pytest.approx(0.9)
    assert result["by_kind"]["simulado"]["roi"] == pytest.approx(-1.0)
    assert result["clv"]["average"] == pytest.approx(1.9 / 1.8 - 1)


def test_banco_antigo_ganha_coluna_origin_sem_perder_apostas(tmp_path):
    import sqlite3

    path = tmp_path / "bt.sqlite"
    with sqlite3.connect(path) as connection:
        connection.execute(
            "CREATE TABLE bets (id INTEGER PRIMARY KEY, created_at TEXT, game_date TEXT, game_key TEXT, "
            "matchup TEXT, kind TEXT, bet_type TEXT, market TEXT, side TEXT, line REAL, selection TEXT, "
            "player_id INTEGER, team TEXT, odds REAL, bookmaker TEXT, probability REAL, expected_value REAL, "
            "grade TEXT, stake REAL, status TEXT DEFAULT 'pendente', result_value REAL, profit REAL, "
            "closing_odds REAL, settled_at TEXT)"
        )
        connection.execute(
            "INSERT INTO bets (created_at,game_date,game_key,matchup,kind,bet_type,market,side,selection,"
            "probability,stake) VALUES ('t','2026-11-01','k','m','simulado','player','pts','Over','A',0.6,1)"
        )
    pick = dict(
        game_date="2026-11-01",
        game_key="k",
        matchup="m",
        bet_type="player",
        market="pts",
        side="Over",
        line=20.5,
        selection="A",
        odds=1.9,
        probability=0.6,
        grade="Boa oportunidade",
        stake=1.0,
    )
    assert tracker.add_auto_bets(path, [pick, pick], 10, 3) == 1
    assert tracker.add_auto_bets(path, [pick | {"line": 21.5}], 10, 3) == 0  # linha mudou: a 1ª vale
    assert tracker.add_auto_bets(path, [pick | {"side": "Under"}], 10, 3) == 0  # outra consulta virou o lado
    others = [pick | {"game_key": f"g{i}"} for i in range(5)]
    assert tracker.add_auto_bets(path, others, 3, 3) == 2  # teto do dia conta o que já foi gravado
    bets = tracker.list_bets(path)
    assert list(bets["kind"]) == ["simulado", *[tracker.AUTO_KIND] * 3]
    assert len(tracker.list_bets(path, tracker.AUTO_KIND)) == 3
    many = pd.concat([bets.assign(selection=f"J{i}") for i in range(20)], ignore_index=True)
    assert len(tracker.metrics(many)["by_player"]) == 20  # todos: a página abre as apostas de qualquer um
    focused = tracker.metrics(bets, focus=tracker.AUTO_KIND)
    assert set(focused["by_kind"]) == {"simulado", tracker.AUTO_KIND}
    assert [row["bets"] for row in focused["by_market"]] == [3]
    # Todos os palpites do dia: mesma aba, sem repetir indicação já gravada e fora do teto das indicações.
    rest = [pick, pick | {"line": 22.5}, pick | {"line": 22.5}]
    assert tracker.add_all_day_bets(path, rest) == 1
    assert tracker.add_all_day_bets(path, rest) == 0
    assert len(tracker.list_bets(path, tracker.AUTO_KIND)) == 3
    assert len(tracker.list_bets(path, tracker.ALL_DAY_KIND)) == 1
    assert tracker.add_auto_bets(path, [pick | {"game_key": "novo"}], 4, 3) == 1  # 'auto_todas' não conta


def _auto(**extra):
    base = dict(
        game_date="2026-11-01", game_key="k", matchup="m", bet_type="player", market="pts", side="Over"
    )
    return base | dict(line=20.5, selection="A", odds=1.9, probability=0.6, grade="x", stake=1.0) | extra


def test_limites_das_automaticas_valem_entre_consultas(tmp_path):
    path = tmp_path / "bt.sqlite"
    assert tracker.add_auto_bets(path, [_auto(player_id=1), _auto(player_id=2)], 10, 3) == 2
    # 2ª consulta: outro mercado do mesmo jogador não entra; só cabe mais um palpite neste jogo.
    later = [_auto(player_id=1, market="reb"), _auto(player_id=3), _auto(player_id=4)]
    assert tracker.add_auto_bets(path, later, 10, 3) == 1
    assert tracker.add_auto_bets(path, [_auto(player_id=1, game_key="outro")], 10, 3) == 1
    assert list(tracker.list_bets(path)["player_id"]) == [1, 2, 3, 1]


def test_todos_os_palpites_nao_gravam_os_dois_lados_entre_consultas(tmp_path):
    path = tmp_path / "bt.sqlite"
    spread = _auto(bet_type="game", market="spread", side="cover", line=4.5, selection="OKC", team="OKC")
    total = _auto(bet_type="game", market="total", line=236.5, selection="GSW @ DEN")
    winner = _auto(bet_type="game", market="moneyline", side="win", line=None, selection="OKC", team="OKC")
    prop = _auto(player_id=1)
    assert tracker.add_all_day_bets(path, [spread, total, winner, prop]) == 4
    # O favorito virou entre uma consulta e outra: vale o lado gravado primeiro.
    flipped = [
        spread | {"line": -4.5, "selection": "MIN", "team": "MIN"},
        total | {"side": "Under"},
        winner | {"selection": "MIN", "team": "MIN"},
        prop | {"side": "Under"},
    ]
    assert tracker.add_all_day_bets(path, flipped) == 0
    assert tracker.add_all_day_bets(path, [total | {"side": "Under", "line": 237.5}]) == 1  # outra linha


def test_tracker_nao_liquida_o_dia_de_hoje(tmp_path):
    path = tmp_path / "bt.sqlite"
    tracker.add_bet(
        path,
        dict(
            game_date="2026-11-01",
            game_key="k",
            matchup="m",
            kind="simulado",
            bet_type="player",
            market="pts",
            side="Over",
            line=1.5,
            selection="x",
            player_id=1,
            team="AAA",
            odds=2.0,
            probability=0.5,
            stake=1,
        ),
    )
    assert (
        tracker.settle_bets(
            path,
            pd.DataFrame(columns=["player_id", "game_date", "pts"]).astype({"game_date": "datetime64[ns]"}),
            pd.DataFrame(columns=["team", "game_date", "pts", "opp_pts"]).astype(
                {"game_date": "datetime64[ns]"}
            ),
            today="2026-11-01",
        )
        == 0
    )


def test_movimento_de_linha(tmp_path):
    path = tmp_path / "bt.sqlite"
    quote = dict(game_key="K", selection_key="x|pts|Over", bookmaker="Casa", line=20.5, odds=1.9)
    tracker.save_odds_snapshot(path, [quote])
    import time

    time.sleep(1.1)
    tracker.save_odds_snapshot(path, [{**quote, "line": 21.5}])
    moves = tracker.line_movements(path, ["K"])
    assert moves["K", "x|pts|Over", "Casa"]["moved"] is True


def test_consulta_guarda_todos_os_jogos_e_linhas_e_o_movimento_segue_a_mesma_linha(tmp_path, monkeypatch):
    path = tmp_path / "bt.sqlite"

    def save(stamp, *quotes):
        monkeypatch.setattr(tracker, "now_iso", lambda: stamp)
        fields = ("game_key", "selection_key", "line", "odds")
        rows = [dict(zip(fields, q, strict=True), bookmaker="Casa") for q in quotes]
        tracker.save_odds_snapshot(path, rows)

    total, prop, winner = "total|Over", "x|pts|Over", "moneyline|AAA"
    save(
        "2026-12-25T10:00:00+00:00",
        ("G1", total, 220.5, 1.90),
        ("G2", total, 235.0, 1.90),  # mesma seleção e casa, outro jogo
        ("G1", prop, 15.5, 1.40),  # linhas alternativas do mesmo jogador
        ("G1", prop, 18.5, 1.95),
        ("G1", prop, 21.5, 2.90),
        ("G1", winner, None, 1.50),
    )
    save(
        "2026-12-25T12:00:00+00:00",
        ("G1", total, 220.5, 1.91),
        ("G2", total, 236.5, 1.90),
        ("G1", prop, 15.5, 1.60),
        ("G1", prop, 18.5, 1.97),  # a principal de antes quase não mudou
        ("G1", prop, 19.5, 2.00),
        ("G1", winner, None, 1.70),
    )
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM odds_snapshots").fetchone() == (12,)
    moves = tracker.line_movements(path, ["G1", "G2"])
    assert {key[:2]: value["moved"] for key, value in moves.items()} == {
        ("G1", total): False,
        ("G2", total): True,
        ("G1", prop): False,
        ("G1", winner): True,
    }
    assert (moves["G1", prop, "Casa"]["first_line"], moves["G1", prop, "Casa"]["last_line"]) == (18.5, 18.5)
    save("2026-12-25T14:00:00+00:00", ("G1", prop, 19.5, 1.90), ("G1", prop, 22.5, 2.60))
    moved = tracker.line_movements(path, ["G1"])["G1", prop, "Casa"]  # a casa retirou a 18,5
    assert moved["moved"] and (moved["first_line"], moved["last_line"]) == (18.5, 19.5)
    assert tracker.line_movements(path, ["sem cotação"]) == {}


def test_fechamento_automatico_usa_a_ultima_cotacao_antes_do_jogo(tmp_path, monkeypatch):
    path, game = tmp_path / "bt.sqlite", "2026-12-25:AAA:BBB"

    def at(clock):
        monkeypatch.setattr(tracker, "now_iso", lambda: f"2026-12-25T{clock}:00+00:00")

    def save(clock, over, under, line=20.5, spread=1.9):
        at(clock)
        base = dict(game_key=game, bookmaker="Casa")
        rows = [("josesilva|pts|Over", line, over), ("josesilva|pts|Under", line, under)]
        rows += [("spread|AAA", -4.5, spread), ("spread|BBB", 4.5, 1.9), ("moneyline|AAA", None, 1.5)]
        tracker.save_odds_snapshot(path, [base | dict(selection_key=k, line=x, odds=o) for k, x, o in rows])

    common = dict(game_date="2026-12-25", game_key=game, matchup="BBB @ AAA", kind="simulado", stake=1)
    common |= dict(bookmaker="Casa", probability=0.55, odds=2.0)
    prop = common | dict(bet_type="player", market="pts", side="Over", line=20.5, selection="José Silva")
    side = common | dict(
        bet_type="game", market="spread", side="cover", line=-4.5, selection="AAA", team="AAA"
    )
    winner = side | dict(market="moneyline", side="win", line=None)
    save("10:00", 2.0, 1.8)
    at("10:01")
    for bet in (prop, side, winner, prop | dict(line=21.5), prop | dict(bookmaker="Outra")):
        tracker.add_bet(path, bet)
    save("12:00", 1.9, 1.9)
    save("17:30", 1.8, 2.0, spread=1.8)
    save("18:30", 1.2, 4.0)  # jogo em andamento: não é fechamento
    at("17:45")
    assert tracker.fill_closing_odds(path, {game: "2026-12-25T18:00Z"}) == 0  # ainda não começou
    at("23:00")
    assert tracker.fill_closing_odds(path, {}) == 0  # sem horário do jogo não há fechamento
    assert tracker.fill_closing_odds(path, {game: "2026-12-25T18:00Z"}) == 3
    assert tracker.fill_closing_odds(path, {game: "2026-12-25T18:00Z"}) == 0
    bets = tracker.list_bets(path)
    assert bets["closing_odds"].tolist()[:3] == [1.8, 1.8, 1.5]
    assert bets["closing_odds"].isna().tolist()[3:] == [True, True]  # outra linha e outra casa não servem
    assert bets["closing_minutes"].tolist()[:3] == [30, 30, 30]
    fair_prop, fair_spread = (1 / 1.8) / (1 / 1.8 + 1 / 2.0), (1 / 1.8) / (1 / 1.8 + 1 / 1.9)
    assert bets["closing_fair"].tolist()[:2] == pytest.approx([fair_prop, fair_spread])
    assert pd.isna(bets["closing_fair"][2])  # sem o outro lado cotado não há chance sem margem
    no_vig = tracker.metrics(bets)["clv"]["no_vig"]
    assert no_vig["bets"] == 2 and no_vig["median_minutes"] == 30
    assert no_vig["average"] == pytest.approx((2 * fair_prop + 2 * fair_spread) / 2 - 1)
    early = tracker.metrics(bets.assign(closing_minutes=329, status="perdida"))  # 5 h antes não é fechamento
    assert early["clv"] is None and early["without_close"] == len(bets)
    tracker.update_bet(path, int(bets["id"][0]), closing_odds=1.7)  # a digitada à mão vale e fica
    assert tracker.fill_closing_odds(path, {game: "2026-12-25T18:00Z"}) == 0
    manual = tracker.list_bets(path).iloc[0]
    assert manual["closing_odds"] == 1.7 and pd.isna(manual["closing_fair"])


def test_banco_antigo_ganha_a_chave_nova_sem_perder_cotacoes_nem_apostas(tmp_path):
    path = tmp_path / "bt.sqlite"
    tracker.add_auto_bets(path, [_auto(player_id=1)], 10, 3)
    old = [("t1", "G1", "total|Over", "Casa", 220.5, 1.9), ("t1", "G1", "moneyline|A", "Casa", None, 1.5)]
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TABLE odds_snapshots")
        connection.execute(
            "CREATE TABLE odds_snapshots (captured_at TEXT NOT NULL, game_key TEXT NOT NULL, "
            "selection_key TEXT NOT NULL, bookmaker TEXT NOT NULL, line REAL, odds REAL NOT NULL, "
            "PRIMARY KEY (captured_at, selection_key, bookmaker))"
        )
        connection.executemany("INSERT INTO odds_snapshots VALUES (?,?,?,?,?,?)", old)
    for _ in range(2):  # a 2ª abertura não migra de novo
        with tracker.connect(path) as connection:
            rows = [tuple(r) for r in connection.execute("SELECT * FROM odds_snapshots ORDER BY rowid")]
            assert rows == old
            tables = {r["name"] for r in connection.execute("SELECT name FROM sqlite_master")}
            assert "odds_snapshots_old" not in tables
    quotes = [
        dict(game_key=g, selection_key="total|Over", bookmaker="Casa", line=1.5, odds=1.9) for g in "AB"
    ]
    tracker.save_odds_snapshot(path, quotes)
    with tracker.connect(path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM odds_snapshots").fetchone()[0] == 4
    assert len(tracker.list_bets(path)) == 1


# ------------------------------------------------------------------ odds feed
def test_parse_de_odds_de_jogo_e_props():
    event = {
        "id": "e1",
        "commence_time": "2026-12-04T01:00:00Z",
        "home_team": "Chicago Bulls",
        "away_team": "Cleveland Cavaliers",
        "bookmakers": [
            {
                "title": "Casa",
                "markets": [
                    {
                        "key": "h2h",
                        "outcomes": [
                            {"name": "Chicago Bulls", "price": 2.1},
                            {"name": "Cleveland Cavaliers", "price": 1.75},
                        ],
                    },
                    {"key": "spreads", "outcomes": [{"name": "Chicago Bulls", "price": 1.91, "point": 3.5}]},
                    {
                        "key": "totals",
                        "outcomes": [
                            {"name": "Over", "price": 1.9, "point": 228.5},
                            {"name": "Under", "price": 0.9, "point": 228.5},
                        ],
                    },
                    {
                        "key": "player_points_rebounds_assists",
                        "outcomes": [
                            {"name": "Over", "description": "Coby White", "price": 1.87, "point": 30.5}
                        ],
                    },
                ],
            }
        ],
    }
    game = parse_game_odds([event])
    assert {q["game_key"] for q in game} == {"2026-12-03:CHI:CLE"}  # data do jogo no horário do leste
    assert {(q["market"], q["team"], q["side"]) for q in game} == {
        ("moneyline", "CHI", "win"),
        ("moneyline", "CLE", "win"),
        ("spread", "CHI", "cover"),
        ("total", "CHI", "Over"),
    }  # a odd 0,9 inválida foi descartada
    props = parse_prop_odds(event)
    assert props == [
        {**props[0], "market": "pra", "side": "Over", "line": 30.5, "odds": 1.87, "player_name": "Coby White"}
    ]
    assert math.isclose(props[0]["odds"], 1.87)


def test_cache_do_contexto_resiste_a_limpeza_concorrente(tmp_path, monkeypatch):
    from src.betting import service

    class ClearedByAnotherThread(dict):
        def __setitem__(self, key, value):  # outra requisição limpa o cache logo depois da gravação
            super().__setitem__(key, value)
            self.clear()

    monkeypatch.setattr(service, "_CACHE", ClearedByAnotherThread())
    assert service.load_context(tmp_path / "nba.db")["history"].empty


@pytest.mark.parametrize(
    ("market", "side", "line", "team", "expected"),
    [
        ("moneyline", "win", None, "AAA", ("ganha", 10.0)),
        ("moneyline", "win", None, "BBB", ("perdida", -10.0)),
        ("spread", "cover", -9.5, "AAA", ("ganha", 10.0)),
        ("spread", "cover", -10.0, "AAA", ("devolvida", 10.0)),
        ("spread", "cover", -10.5, "AAA", ("perdida", 10.0)),
        ("spread", "cover", 10.5, "BBB", ("ganha", -10.0)),
        ("spread", "cover", 9.5, "BBB", ("perdida", -10.0)),
        ("total", "Over", 209.5, "AAA", ("ganha", 210.0)),
        ("total", "Under", 209.5, "AAA", ("perdida", 210.0)),
        ("total", "Under", 210.0, "AAA", ("devolvida", 210.0)),
    ],
)
def test_liquidacao_de_vencedor_handicap_e_total(market, side, line, team, expected):
    day = pd.Timestamp("2026-12-12")
    scores = [("AAA", 110, 100), ("BBB", 100, 110)]
    rows = [dict(team=t, game_date=day, pts=pts, opp_pts=opp) for t, pts, opp in scores]
    teams = tracker.index_by_day(pd.DataFrame(rows), "team")
    bet = dict(bet_type="game", game_date="2026-12-12", game_key="2026-12-12:AAA:BBB")
    bet |= dict(market=market, side=side, line=line, team=team)
    assert tracker.resolve(bet, teams, teams) == expected


def test_jogo_adiado_anula_a_aposta_e_jogo_sem_box_score_continua_pendente(tmp_path):
    from src.live_store import called_off_games, save_live_games
    from src.live_types import LiveGame

    db = tmp_path / "nba.db"
    states = {"AAA": "unavailable", "CCC": "final"}
    save_live_games(
        db,
        [
            LiveGame(h, "teste", "2026-12-24", "2026-27", h, "BBB", s, "2026-12-24T00:00Z")
            for h, s in states.items()
        ],
    )
    postponed = "2026-12-24:AAA:BBB"
    assert called_off_games(db, "2026-12-25") == set()  # espera dois dias: pode ser só atraso da fonte
    assert called_off_games(db, "2026-12-26") == {postponed}
    empty = pd.DataFrame(columns=["player_id", "team", "game_date"])
    for kind, player in (("player", 1), ("game", None)):
        bet = dict(
            bet_type=kind, player_id=player, team="AAA", game_date="2026-12-24", market="total", line=1.5
        )
        assert tracker.resolve(bet | {"game_key": postponed}, empty, empty, None, {postponed}) == (
            "anulada",
            None,
        )
        assert (
            tracker.resolve(bet | {"game_key": "2026-12-24:CCC:BBB"}, empty, empty, None, {postponed}) is None
        )


def test_provisional_player_id_settles_by_the_official_id_after_reconciliation(tmp_path):
    import sqlite3

    from src.betting import service
    from src.store import init_db

    players = tracker.index_by_day(
        pd.DataFrame([dict(player_id=1628, game_date=pd.Timestamp("2026-12-12"), pts=25.0)]), "player_id"
    )
    teams = tracker.index_by_day(
        pd.DataFrame([dict(team="AAA", game_date=pd.Timestamp("2026-12-12"), pts=110, opp_pts=100)]), "team"
    )
    bet = dict(
        bet_type="player",
        player_id=-1,
        team="AAA",
        game_date="2026-12-12",
        market="pts",
        line=19.5,
        side="Over",
    )
    assert tracker.resolve(bet, players, teams) == ("anulada", None)  # sem o alias: anulada para sempre
    assert tracker.resolve(bet, players, teams, {-1: 1628}) == ("ganha", 25.0)

    path = tmp_path / "nba.db"
    init_db(path)
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO player_id_aliases VALUES (-1, 1628)")
    db.close()
    assert service._player_aliases(path) == {-1: 1628}
    assert service._player_aliases(tmp_path / "nao-existe.db") == {}


def test_moneyline_e_spread_ganham_probabilidade_sem_margem_do_adversario():
    from src.betting.service import _best_quotes

    def q(market, team, side, line, odds, book="Casa"):
        return dict(market=market, team=team, side=side, line=line, odds=odds, bookmaker=book)

    quotes = [
        q("moneyline", "HOM", "win", None, 1.5),
        q("moneyline", "AWY", "win", None, 2.6),
        q("spread", "HOM", "cover", -5.5, 1.91),
        q("spread", "AWY", "cover", 5.5, 1.91),
        q("spread", "AWY", "cover", 4.5, 2.05, "Outra"),  # linha diferente, sem par na casa
    ]
    rows = _best_quotes(quotes, ("market", "team"))
    best = {(r["market"], r["team"], None if pd.isna(r["line"]) else r["line"]): r for r in rows}
    home_ml = best[("moneyline", "HOM", None)]["fair_probability"]
    assert home_ml == pytest.approx((1 / 1.5) / (1 / 1.5 + 1 / 2.6))
    assert best[("spread", "HOM", -5.5)]["fair_probability"] == pytest.approx(0.5)
    assert best[("spread", "AWY", 4.5)].get("fair_probability") is None


def test_todos_os_palpites_um_lado_por_linha():
    def card(side, hit, line=20.5, **extra):
        base = dict(game_key="g", player_id=1, market="pts", bet_type="player", line=line, side=side)
        base["odds"] = 1.9
        return base | {"hit_probability": hit} | extra

    cards = [
        card("Over", 0.55),
        card("Under", 0.45),  # mesmo lado contrário da linha
        card("Over", 0.40, line=24.5),
        card("Over", 0.60, line=18.5, injury_status="Fora"),
        card("Over", 0.70, line=16.5, odds=None),
        card("Over", 0.44, line=12.5, projection=13.1),
        card("Under", 0.56, line=12.5, projection=13.1),  # Under contra a projeção: a linha fica sem palpite
        card("Under", 0.57, line=14.5, projection=13.1),
        card("cover", 0.52, line=-5.5, bet_type="game", player_id=None, market="spread", team="A"),
        card("cover", 0.48, line=5.5, bet_type="game", player_id=None, market="spread", team="B"),
    ]
    picks = grading.one_side_per_line(cards)
    assert sorted((c["market"], c["line"], c["side"]) for c in picks) == [
        ("pts", 14.5, "Under"),
        ("pts", 20.5, "Over"),
        ("pts", 24.5, "Over"),
        ("spread", -5.5, "cover"),
    ]
