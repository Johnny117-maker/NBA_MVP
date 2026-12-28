"""API de ponta a ponta com um banco pequeno: quadro → card com EV → tracker → múltipla."""

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from api import main
from src.betting import service
from src.betting.grading import UNPROVEN_MARKET
from src.live_providers import ApiKeys
from src.live_store import save_live_games, set_state
from src.live_types import LiveGame
from src.store import upsert_player_games

TODAY = service.today_et()
SEASON = "2026-27"


def _player_games() -> pd.DataFrame:
    rng = np.random.default_rng(11)
    rows = []
    start = TODAY - timedelta(days=40)
    for i in range(20):
        day = start + timedelta(days=2 * i)
        game_id = f"00{i:04d}"
        for team, opponent, is_home in (("AAA", "BBB", 1), ("BBB", "AAA", 0)):
            for slot in range(3):
                pid = (1 if team == "AAA" else 4) + slot
                pts = float(rng.poisson(24 if slot == 0 else 12))
                rows.append(
                    dict(
                        game_id=game_id,
                        player_id=pid,
                        game_date=day.isoformat(),
                        season=SEASON,
                        player_name=f"Jogador {pid}",
                        team=team,
                        opponent=opponent,
                        is_home=is_home,
                        minutes=34.0 if slot == 0 else 26.0,
                        pts=pts,
                        oreb=1.0,
                        dreb=5.0,
                        reb=6.0,
                        ast=float(rng.poisson(5)),
                        stl=1.0,
                        blk=0.0,
                        tov=2.0,
                        pf=2.0,
                        fgm=pts // 2.4,
                        fga=pts // 1.1,
                        fg3m=float(rng.poisson(2)),
                        fg3a=6.0,
                        ftm=3.0,
                        fta=4.0,
                        is_starter=1,
                    )
                )
    return pd.DataFrame(rows)


@pytest.fixture
def client(tmp_path, monkeypatch):
    db = tmp_path / "data" / "nba.db"
    db.parent.mkdir()
    upsert_player_games(_player_games(), db)
    kickoff = (pd.Timestamp.now(tz="UTC") + pd.Timedelta(hours=6)).strftime("%Y-%m-%dT%H:%MZ")
    game = LiveGame(
        "x1", "teste", TODAY.isoformat(), SEASON, "AAA", "BBB", "pre", "2026-12-03T00:00Z", kickoff=kickoff
    )
    save_live_games(db, [game])
    quotes = [
        dict(
            game_key=game.key,
            kind="player",
            market="pts",
            player_name="Jogador 1",
            name_key="jogador1",
            side=side,
            line=17.5,
            odds=1.95,
            bookmaker="Casa",
            updated_at=None,
            selection_key=f"jogador1|pts|{side}",
        )
        for side in ("Over", "Under")
    ] + [
        dict(
            game_key=game.key,
            kind="player",
            market="pts",
            player_name="Jogador 4",
            name_key="jogador4",
            side="Over",
            line=17.5,
            odds=1.95,
            bookmaker="Casa",
            updated_at=None,
            selection_key="jogador4|pts|Over",
        )
    ]
    set_state(db, f"odds_board:{TODAY.isoformat()}", quotes)
    monkeypatch.setattr("src.store.DEFAULT_DB_PATH", db)
    monkeypatch.setenv("NBA_TRACKER_PATH", str(tmp_path / "bt.sqlite"))
    monkeypatch.delenv("NBA_ODDS_API_KEY", raising=False)
    # Nunca ler o secrets.toml real: com chave nele, o teste consultaria a The Odds API.
    monkeypatch.setattr("src.provider_settings.secrets_path", lambda: tmp_path / "sem-secrets.toml")
    main._board_cache.clear()
    main._report_cache.clear()
    service._CACHE.clear()
    return TestClient(main.app)


def test_quadro_tem_cards_com_odd_real_e_ev(client):
    board = client.get("/api/board").json()
    assert board["data_status"]["odds_available"] is True
    priced = [c for c in board["cards"] if c["type"] == "priced"]
    assert {c["selection"] for c in priced} == {"Jogador 1", "Jogador 4"}
    card = next(c for c in priced if c["selection"] == "Jogador 1" and c["side"] == "Over")
    assert card["implied_probability"] == pytest.approx(1 / 1.95)
    assert card["expected_value"] == pytest.approx(card["probability"] * 1.95 - 1, abs=1e-9)
    assert card["edge"] == pytest.approx(card["probability"] - 1 / 1.95, abs=1e-9)
    assert card["fair_probability"] == pytest.approx(0.5)  # dois lados a 1,95 → sem margem 50%
    # Sem boletim de lesões no banco: nunca "Boa" nem "Excelente".
    assert all(c["grade"] not in {"Excelente oportunidade", "Boa oportunidade"} for c in board["cards"])
    assert any("Boletim de lesões" in r for r in card["risks"])
    assert card["profile"]["season_games"] == 20


def test_indicacoes_do_dia_pela_chance_de_acerto(client, monkeypatch):
    board = client.get("/api/board").json()
    assert not board["data_status"]["injury_bulletin_ok"]
    assert not [c for c in board["cards"] if c["top_pick"]]  # sem boletim válido não há indicação de jogador
    monkeypatch.setattr(service, "bulletin_usable", lambda _state: True)
    main._board_cache.clear()
    early = client.get("/api/board").json()
    assert not early["data_status"]["engine_ready"]
    # Antes do motor não há indicação.
    assert early["cards"] and not [c for c in early["cards"] if c["top_pick"]]
    set_state(main.db_path(), f"{service.ML_STATE_PREFIX}{TODAY.isoformat()}", {"markets": {}, "players": {}})
    main._board_cache.clear()
    cards = client.get("/api/board").json()["cards"]
    over_1 = next(c for c in cards if c["selection"] == "Jogador 1" and c["side"] == "Over")
    over_4 = next(c for c in cards if c["selection"] == "Jogador 4")
    # Prop: média do modelo com o mercado sem margem (sem o outro lado, tira a margem típica).
    assert over_1["hit_probability"] == pytest.approx((over_1["probability"] + 0.5) / 2)
    assert over_4["hit_probability"] == pytest.approx((over_4["probability"] + 1 / 1.95 / 1.067) / 2)
    picks = [c for c in cards if c["top_pick"]]
    # Sem teto: modelo acima de 70% entra (decisão do dono, 2026-12-26).
    assert max(c["probability"] for c in picks) > service.grading.MAX_PROP_PROBABILITY
    # Uma linha por jogador e mercado: Over e Under do Jogador 1 nunca entram juntos.
    assert len([c for c in picks if c["selection"] == "Jogador 1"]) == 1
    assert {c["selection"] for c in picks} == {"Jogador 1", "Jogador 4"}
    # Indicações à frente, pela chance; o resto segue a ordem por classificação.
    assert cards[: len(picks)] == sorted(picks, key=lambda c: -c["hit_probability"])
    overview = client.get("/api/overview").json()
    assert [c["id"] for c in overview["top_opportunities"]] == [c["id"] for c in picks][:3]


def test_quadro_avisa_quando_a_previsao_nao_foi_gravada(client, monkeypatch):
    import sqlite3

    assert client.get("/api/board").json()["data_status"]["predictions_saved"] is True

    def ocupado(*_args):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr("src.ml.tracking.record_predictions", ocupado)
    main._board_cache.clear()
    assert client.get("/api/board").json()["data_status"]["predictions_saved"] is False


def test_jogos_e_analise_do_confronto(client):
    games = client.get("/api/games").json()
    assert len(games) == 1 and games[0]["open_for_bets"]
    detail = client.get(f"/api/games/{games[0]['game_key']}").json()
    assert detail["home_team"]["team"] == "AAA"
    assert len(detail["head_to_head"]) == 5
    assert client.get("/api/games/2026-01-01:XXX:YYY").status_code == 404


def test_jogadores_e_times(client):
    found = client.get("/api/players", params={"q": "jogador 1"}).json()
    assert found[0]["player_id"] == 1
    detail = client.get("/api/players/1", params={"market": "pra", "line": 30.5}).json()
    assert detail["projection"]["line"] == 30.5
    assert 0 <= detail["projection"]["over"] <= 1
    rates = {r["window"]: r for r in detail["hit_rates"]}
    assert rates["L15"]["games"] == 15
    assert rates["Temporada"]["games"] == len(detail["profile"]["recent"]) == 20
    assert all(r["over"] + r["under"] + r["push"] == r["games"] for r in rates.values())
    # Sem linha informada vale a linha da casa no quadro de hoje (17,5), não a referência estatística.
    default = client.get("/api/players/1", params={"market": "pts"}).json()
    assert default["projection"]["line"] == 17.5 and default["projection"]["line_source"] == "Casa: Casa"
    # Lado a lado: mercado 50/50 (1,95 nos dois lados) e a mesma média que o card do quadro usa.
    sides = default["comparison"]["sides"]
    assert sides["Over"]["market"] == pytest.approx(0.5) and sides["Over"]["two_sided"]
    assert sides["Over"]["average"] == pytest.approx((default["projection"]["over"] + 0.5) / 2)
    assert sides["Under"]["average"] == pytest.approx((default["projection"]["under"] + 0.5) / 2)
    assert detail["comparison"]["sides"] == {} and detail["comparison"]["pick"] is None  # PRA sem cotação
    assert default["opponent"] == "BBB"
    assert client.get("/api/players/1", params={"market": "xyz"}).status_code == 422
    assert client.get("/api/players/999").status_code == 404
    leaders = client.get("/api/players/leaders", params={"market": "pts"}).json()
    assert leaders[0]["season_mean"] >= leaders[-1]["season_mean"]
    teams = client.get("/api/teams").json()
    assert {t["team"] for t in teams} == {"AAA", "BBB"}
    # Só 3 jogadores por time aqui: posses incompletas. Valores reais foram conferidos no banco (pace ~100).
    assert all(t["pace"] > 0 and t["ortg"] > 0 for t in teams)


def test_filtros_recortam_historico_sem_mudar_a_projecao(client):
    base = client.get("/api/players/1", params={"market": "pts"}).json()
    home = client.get("/api/players/1", params={"market": "pts", "venue": "home", "versus": "BBB"}).json()
    assert len(home["games"]) == len(base["games"]) == 20  # AAA só joga em casa neste banco
    away = client.get("/api/players/1", params={"market": "pts", "venue": "away"}).json()
    assert away["games"] == [] and all(r["games"] == 0 for r in away["hit_rates"])
    assert away["projection"] == base["projection"]
    rested = client.get("/api/players/1", params={"market": "pts", "rest": "1", "min_minutes": 30}).json()
    assert len(rested["games"]) == 19  # jogos dia sim, dia não; o 1º não tem anterior
    assert client.get("/api/players/1", params={"rest": "x"}).status_code == 422


def test_temporadas_anteriores_entram_so_no_historico(client, tmp_path):
    base = client.get("/api/players/1", params={"market": "pra", "seasons": 3}).json()
    assert (
        base["filter_options"]["past_seasons"] == 0 and len(base["games"]) == 20
    )  # sem arquivos: só a atual

    def box(year, day, pid, name, team, opponent, pts):
        return {
            "game_id": year * 100 + day, "season": year, "season_type": 2, "athlete_id": pid,
            "athlete_display_name": name, "athlete_position_abbreviation": "G", "team_abbreviation": team,
            "opponent_team_abbreviation": opponent, "home_away": "home", "starter": True,
            "game_date": f"{year - 1}-11-{day:02d}", "minutes": 30.0, "did_not_play": False, "reason": "",
            "team_score": 100, "opponent_team_score": 90, "points": pts, "rebounds": 5, "assists": 4,
            "steals": 1, "blocks": 0, "turnovers": 2, "three_point_field_goals_made": 1,
            "three_point_field_goals_attempted": 3, "field_goals_made": 8, "field_goals_attempted": 16,
            "free_throws_made": 3, "free_throws_attempted": 4, "offensive_rebounds": 1,
            "defensive_rebounds": 4, "fouls": 2, "plus_minus": 0,
        }  # fmt: skip

    folder = main.db_path().parent / "history" / "espn_nba_player_boxscores"
    folder.mkdir(parents=True)
    rows = {
        2026: [
            box(2026, 1, 901, "Jogador 1", "BOS", "MIN", 30),
            box(2026, 1, 902, "Jogador 2", "BOS", "MIN", 12),
            box(2026, 5, 901, "Jogador 1", "BOS", "LAL", 20),
        ],
        2027: [
            box(2027, 1, 901, "Jogador 1", "BOS", "NYK", 9),
            box(2027, 1, 902, "Jogador 2", "BOS", "NYK", 9),
        ],
    }
    for year, items in rows.items():
        pd.DataFrame(items).to_parquet(folder / f"player_box_{year}.parquet")
    service._CACHE.clear()

    both = client.get("/api/players/1", params={"market": "pra", "seasons": 2}).json()
    assert [g["value"] for g in both["games"][:2]] == [39.0, 29.0] and len(both["games"]) == 22
    assert both["projection"] == base["projection"] and both["profile"] == base["profile"]
    versus = client.get("/api/players/1", params={"market": "pra", "seasons": 2, "versus": "MIN"}).json()
    assert [g["date"] for g in versus["games"]] == ["2025-11-01"]
    without = client.get("/api/players/1", params={"market": "pra", "seasons": 2, "without": 2}).json()
    assert [g["date"] for g in without["games"]] == ["2025-11-05"]
    assert len(client.get("/api/players/1", params={"market": "pra"}).json()["games"]) == 20
    assert client.get("/api/players/1", params={"seasons": 4}).status_code == 422


def test_bet_tracker_pela_api(client):
    card = next(c for c in client.get("/api/board").json()["cards"] if c["side"] == "Over")
    created = client.post("/api/bets", json={"card_id": card["id"], "kind": "apostado", "stake": 10})
    assert created.status_code == 201
    bet_id = created.json()["id"]
    again = {"card_id": card["id"], "kind": "apostado", "stake": 10}
    refused = client.post("/api/bets", json=again)
    assert refused.status_code == 409 and "já está registrado" in refused.json()["detail"]
    for body in (again | {"repeat": True}, again | {"kind": "simulado"}):  # confirmada, ou de outro tipo
        extra = client.post("/api/bets", json=body)
        assert extra.status_code == 201
        client.delete(f"/api/bets/{extra.json()['id']}")
    bets = client.get("/api/bets").json()
    assert bets[0]["odds"] == 1.95 and bets[0]["status"] == "pendente"
    assert client.patch(f"/api/bets/{bet_id}", json={"closing_odds": 1.85}).status_code == 200
    assert (
        client.post("/api/bets", json={"card_id": "2026-01-01:x", "kind": "simulado", "stake": 1}).status_code
        == 404
    )
    assert (
        client.post("/api/bets", json={"card_id": card["id"], "kind": "apostado", "stake": -1}).status_code
        == 422
    )
    assert client.post("/api/bets/settle").json() == {"settled": 0}  # jogo de hoje ainda não acabou
    metrics = client.get("/api/bets/metrics").json()
    assert metrics["clv"]["average"] == pytest.approx(1.95 / 1.85 - 1)
    assert client.delete(f"/api/bets/{bet_id}").status_code == 204
    assert client.get("/api/bets").json() == []


def test_leitura_sem_odd_exige_odd_para_registrar_aposta(client):
    readings = client.get("/api/board").json()["readings"]
    if not readings:
        pytest.skip("Nenhuma leitura passou do limiar de probabilidade neste banco.")
    reading = readings[0]
    assert reading["odds"] is None and reading["expected_value"] is None
    response = client.post("/api/bets", json={"card_id": reading["id"], "kind": "apostado", "stake": 5})
    assert response.status_code == 422


def test_multipla_pela_api(client):
    cards = [c for c in client.get("/api/board").json()["cards"] if c["side"] == "Over"]
    result = client.post("/api/parlay", json={"card_ids": [c["id"] for c in cards], "stake": 10})
    assert result.status_code == 200
    body = result.json()
    assert body["combined_odds"] == pytest.approx(1.95**2)
    assert body["potential_return"] == pytest.approx(10 * 1.95**2)
    assert len(body["selections"]) == 2
    assert client.post("/api/parlay", json={"card_ids": [cards[0]["id"]] * 2}).status_code == 422
    both = [c["id"] for c in client.get("/api/board").json()["cards"] if c["selection"] == "Jogador 1"]
    refused = client.post("/api/parlay", json={"card_ids": both})  # Over e Under 17,5 do mesmo jogador
    assert refused.status_code == 422 and "não podem acertar juntas" in refused.json()["detail"]


def test_odds_sem_chave_respondem_indisponivel(client):
    response = client.post("/api/odds/refresh")
    assert response.status_code == 409
    assert "indisponíveis" in response.json()["detail"]


def test_saude_e_visao_geral(client):
    health = client.get("/api/health").json()
    assert health["status"] == "ok" and health["odds_key_configured"] is False
    overview = client.get("/api/overview").json()
    assert overview["games"] == 1
    assert sum(overview["grade_counts"].values()) == len(client.get("/api/board").json()["cards"])


def test_data_invalida(client):
    assert client.get("/api/board", params={"day": "ontem"}).status_code == 422


def test_desempenho_do_modelo(client):
    report = client.get("/api/model/performance").json()
    assert "ROI histórico" in report["roi_note"]
    assert report["props"]["available"] in {True, False}


def test_jogo_de_amanha_nao_vira_card_hoje(client):
    assert service.today_et() == TODAY
    assert date.fromisoformat(client.get("/api/board").json()["day"]) == TODAY


def test_card_usa_projecao_do_modelo_aprovado(client):
    over = [0.99] * 17 + [0.61] + [0.2] * 20  # índice 17 = linha 17,5
    set_state(
        main.db_path(),
        f"{service.ML_STATE_PREFIX}{TODAY.isoformat()}",
        {
            "players": {"1|pts": {"mean": 19.0, "low": 12.0, "high": 26.0, "over": over}},
            "markets": {
                "pts": {
                    "version": "pts-teste",
                    "selected": "xgboost",
                    "test": {
                        "improvement": 0.021,
                        "test_rows": 60129,
                        "fold_wins": 9,
                        "folds": 9,
                        "ece": 0.013,
                    },
                }
            },
        },
    )
    cards = client.get("/api/board", params={"refresh": True}).json()["cards"]
    over_card = next(c for c in cards if c["selection"] == "Jogador 1" and c["side"] == "Over")
    under_card = next(c for c in cards if c["selection"] == "Jogador 1" and c["side"] == "Under")
    assert over_card["model"]["source"] == "ml" and over_card["projection"] == 19.0
    # Sem recalibração nas linhas reais, a P de 1º estágio é a servida.
    assert over_card["raw_probability"] == pytest.approx(0.61)
    assert over_card["probability"] == pytest.approx(0.61) and over_card["push_probability"] == 0
    assert under_card["probability"] == pytest.approx(0.39)
    # Projeção 19,0 acima da linha 17,5: o Under nunca é indicado, qualquer que seja o EV.
    assert under_card["grade"] in ("Sem vantagem estatística", "Evitar aposta")
    assert under_card["reasons"][0].startswith("Under com a projeção acima da linha")
    assert over_card["expected_value"] == pytest.approx(0.61 * 1.95 - 1)
    other = next(c for c in cards if c["selection"] == "Jogador 4")  # sem projeção: método atual
    assert other["model"]["source"] == "metodo_atual"


@pytest.mark.parametrize(
    ("method", "path"),
    [("post", "/api/odds/refresh"), ("post", "/api/bets/settle"), ("delete", "/api/bets/1")],
)
def test_escrita_vinda_de_outro_site_e_recusada(client, method, path):
    response = getattr(client, method)(path, headers={"Origin": "https://site-qualquer.example"})
    assert response.status_code == 403  # antes executava: o CORS só bloqueia a leitura da resposta


def test_escrita_do_proprio_site_e_sem_origem_seguem_normais(client):
    assert client.post("/api/odds/refresh", headers={"Origin": "http://localhost:3000"}).status_code == 409
    assert client.post("/api/odds/refresh").status_code == 409  # sem chave: indisponível, mas aceito
    assert client.get("/api/board", headers={"Origin": "https://site-qualquer.example"}).status_code == 200


def test_falha_parcial_nas_odds_nao_apaga_cotacoes_anteriores(client, monkeypatch):
    from src.live_providers import ProviderError
    from src.live_store import get_state

    key = f"odds_board:{TODAY.isoformat()}"
    before = get_state(main.db_path(), key)
    game_key = before[0]["game_key"]
    old_game_quote = dict(
        game_key=game_key,
        kind="game",
        market="moneyline",
        team="AAA",
        side="AAA",
        line=None,
        odds=1.8,
        bookmaker="Casa",
        updated_at=None,
        selection_key="ml|AAA",
    )
    set_state(main.db_path(), key, [*before, old_game_quote])
    set_state(main.db_path(), "odds_board:2000-01-01", [old_game_quote])  # semanas atrás: é podado
    new_prop = before[0] | {"odds": 2.05}

    def game_odds_fail(_client):
        raise ProviderError("The Odds API: HTTP 500.")

    monkeypatch.setattr(main, "load_api_keys", lambda: ApiKeys(odds="chave-de-teste"))
    monkeypatch.setattr(main, "fetch_game_odds", game_odds_fail)
    monkeypatch.setattr(main, "fetch_prop_odds", lambda _client, _key: [new_prop])
    result = client.post("/api/odds/refresh").json()
    assert result["quotes"] == 1 and result["errors"]
    after = get_state(main.db_path(), key)
    assert old_game_quote in after  # odds dos jogos falharam: as antigas ficam
    assert [q for q in after if q["kind"] == "player"] == [new_prop]  # props deram certo: substituídas
    assert get_state(main.db_path(), "odds_board:2000-01-01") is None


def test_segunda_fonte_de_odds_completa_sem_apagar_a_primeira(client, monkeypatch):
    from src.live_providers import ProviderError
    from src.live_store import get_state

    key = f"odds_board:{TODAY.isoformat()}"
    pts = get_state(main.db_path(), key)
    fresh = pd.Timestamp.now(tz="UTC").isoformat()
    steals = pts[0] | dict(
        source="SportsGameOdds",
        market="stl",
        side="Over",
        line=0.5,
        odds=1.9,
        updated_at=fresh,
        selection_key="jogador1|stl|Over",
    )
    keys = ApiKeys(odds="chave-de-teste", sportsgameodds="outra-chave")
    monkeypatch.setattr(main, "load_api_keys", lambda: keys)
    monkeypatch.setattr(main, "fetch_game_odds", lambda _client: [])
    monkeypatch.setattr(main, "fetch_prop_odds", lambda _client, _key: pts)
    monkeypatch.setattr(main, "fetch_sgo_props", lambda _client, _games, _uncovered: [steals])
    monkeypatch.setattr(
        main, "record_day_bets", lambda board: {"all_day_bets": main._record_all_day_bets(board)}
    )
    result = client.post("/api/odds/refresh").json()
    assert (result["quotes"], result["observed_quotes"], result["errors"]) == (len(pts) + 1, 1, [])

    board = client.get("/api/board").json()
    assert board["data_status"]["odds_sources"] == ["The Odds API", "SportsGameOdds"]
    card = next(c for c in board["cards"] if c["market"] == "stl")
    # Mercado sem histórico contra linhas reais: aparece, mas não é indicado, bem avaliado nem gravado.
    assert not card["top_pick_eligible"] and card["grade"] in ("Sem vantagem estatística", "Evitar aposta")
    recorded = client.get("/api/bets", params={"kind": "todos_palpites"}).json()
    assert {b["market"] for b in recorded} == {"pts"}
    assert "stl" in {r["market"] for r in client.get("/api/props/panel").json()["rows"]}

    def fail(*_args):
        raise ProviderError("SportsGameOdds: HTTP 429.")

    monkeypatch.setattr(main, "fetch_sgo_props", fail)  # a segunda cai: as linhas dela ficam
    newer = [q | {"odds": 1.99} for q in pts]
    monkeypatch.setattr(main, "fetch_prop_odds", lambda _client, _key: newer)
    assert client.post("/api/odds/refresh").json()["errors"] == ["SportsGameOdds: HTTP 429."]
    after = get_state(main.db_path(), key)
    assert steals in after and [q for q in after if q["market"] == "pts"] == newer


def test_sem_credito_a_segunda_fonte_cobre_so_os_jogos_que_faltaram(client, monkeypatch):
    from src.live_providers import ProviderError
    from src.live_store import get_state

    key = f"odds_board:{TODAY.isoformat()}"
    old = get_state(main.db_path(), key)
    game_key = old[0]["game_key"]
    reserve = [q | {"source": "SportsGameOdds", "odds": 1.87} for q in old]
    asked = []

    def sgo(_client, _games, uncovered):
        asked.append(list(uncovered))
        return reserve if uncovered and len(asked) > 1 else []

    def no_credit(*_args):
        raise ProviderError("The Odds API: limite local de consultas atingido.")

    keys = ApiKeys(odds="chave-de-teste", sportsgameodds="outra-chave")
    monkeypatch.setattr(main, "load_api_keys", lambda: keys)
    monkeypatch.setattr(main, "fetch_game_odds", no_credit)
    monkeypatch.setattr(main, "fetch_prop_odds", no_credit)
    monkeypatch.setattr(main, "fetch_sgo_props", sgo)
    client.post("/api/odds/refresh")
    assert get_state(main.db_path(), key) == old  # a reserva veio vazia: nada se perde
    result = client.post("/api/odds/refresh").json()
    assert get_state(main.db_path(), key) == reserve and result["observed_quotes"] == 0
    assert result["errors"][-1] == "SportsGameOdds cobriu pontos, rebotes e assistências em 1 jogo(s)."
    board = client.get("/api/board").json()
    assert board["data_status"]["odds_sources"] == ["SportsGameOdds"]
    assert board["cards"]  # sem o bloqueio de mercado em observação: contam para as indicações
    assert not any(UNPROVEN_MARKET in c["reasons"] for c in board["cards"])

    monkeypatch.setattr(main, "fetch_prop_odds", lambda _client, _key: old)  # o crédito voltou
    client.post("/api/odds/refresh")
    assert asked == [[game_key], [game_key], []] and get_state(main.db_path(), key) == old


def test_consulta_de_odds_grava_recomendacoes_como_apostas_automaticas_uma_vez(client, monkeypatch):
    from src.live_store import get_state

    quotes = get_state(main.db_path(), f"odds_board:{TODAY.isoformat()}")  # cotações do cenário de teste
    card = dict(
        game_key=f"{TODAY.isoformat()}:AAA-BBB",
        matchup="BBB @ AAA",
        bet_type="player",
        market="pts",
        side="Over",
        line=20.5,
        selection="Jogador A",
        player_id=7,
        team="AAA",
        odds=1.95,
        bookmaker="Casa",
        probability=0.58,
        expected_value=0.13,
        grade="Boa oportunidade",
        hit_probability=0.55,
        top_pick=True,
    )
    board = {
        "games": [],
        "data_status": {"engine_ready": False},
        "cards": [
            card,
            card | {"selection": "Sem odd", "odds": None},
            # Gravação que ficou para depois: odd de mais de 2 h já não existe na casa.
            card
            | {"selection": "Odd vencida", "top_pick": False, "line": 30.5}
            | {"quote_updated_at": "2020-01-01T00:00:00Z"},
            # Classificação por valor não decide mais: só as indicações "Maior chance" entram.
            card | {"selection": "Boa fora das indicações", "top_pick": False, "line": 22.5},
            card
            | {"selection": "Sem EV", "player_id": 8, "grade": "Sem vantagem estatística"}
            | {"expected_value": -0.01},
        ],
    }
    monkeypatch.setattr(main, "get_board", lambda *_args, **_kwargs: board)
    monkeypatch.setattr(main, "load_api_keys", lambda: ApiKeys(odds="chave-de-teste"))
    monkeypatch.setattr(main, "fetch_game_odds", lambda _client: quotes)
    early = client.post("/api/odds/refresh").json()
    assert (early["auto_bets"], early["all_day_bets"]) == (0, 0)  # motor do dia ainda calculando
    assert client.get("/api/bets", params={"kind": "automatico"}).json() == []
    board["data_status"]["engine_ready"] = True
    first = client.post("/api/odds/refresh").json()
    assert (first["auto_bets"], first["all_day_bets"]) == (2, 1)  # o resto do dia vai para Todos os palpites
    second = client.post("/api/odds/refresh").json()
    assert (second["auto_bets"], second["all_day_bets"]) == (0, 0)  # 2ª consulta não duplica
    rest = client.get("/api/bets", params={"kind": "todos_palpites"}).json()
    assert [a["selection"] for a in rest] == ["Boa fora das indicações"]
    autos = client.get("/api/bets", params={"kind": "automatico"}).json()
    assert {a["selection"] for a in autos} == {"Jogador A", "Sem EV"}
    auto = next(a for a in autos if a["selection"] == "Jogador A")
    assert (auto["stake"], auto["odds"], auto["status"]) == (1.0, 1.95, "pendente")
    assert auto["probability"] == 0.55  # grava a chance de acerto mostrada, não a do modelo
    metrics = client.get("/api/bets/metrics", params={"focus": "automatico"}).json()
    assert metrics["by_kind"]["automatico"]["bets"] == 2
    assert [row["bets"] for row in metrics["by_market"]] == [2]


def test_consulta_de_odds_comeca_pelo_jogo_mais_proximo(client, monkeypatch):
    from src.live_providers import ProviderError

    tipoffs = {"A": "2026-12-26T03:00Z", "B": "2026-12-25T17:00Z", "C": "2026-12-26T00:30Z"}
    games = [
        dict(game_key=k, home=k, away="X", open_for_bets=k != "D", tipoff=t)
        for k, t in (tipoffs | {"D": None}).items()
    ]
    asked = []

    def props(_client, key):
        asked.append(key)
        if len(asked) > 2:
            raise ProviderError("The Odds API: limite local de consultas atingido.")
        return []

    board = {"games": games, "cards": [], "data_status": {"engine_ready": True}}
    monkeypatch.setattr(main, "get_board", lambda *_args, **_kwargs: board)
    monkeypatch.setattr(main, "load_api_keys", lambda: ApiKeys(odds="chave-de-teste"))
    monkeypatch.setattr(main, "fetch_game_odds", lambda _client: [])
    monkeypatch.setattr(main, "fetch_prop_odds", props)
    errors = client.post("/api/odds/refresh").json()["errors"]
    assert asked == ["B", "C", "A"]  # o jogo já começado (D) nem é consultado
    assert errors == ["X @ A: The Odds API: limite local de consultas atingido."]


def test_atualizacao_de_odds_simultanea_responde_409_sem_gastar_creditos(client, monkeypatch):
    def nao_chamar(*_args):
        raise AssertionError("não deveria consultar a The Odds API")

    monkeypatch.setattr(main, "load_api_keys", lambda: ApiKeys(odds="chave-de-teste"))
    monkeypatch.setattr(main, "fetch_game_odds", nao_chamar)
    assert main._odds_lock.acquire(blocking=False)
    try:
        response = client.post("/api/odds/refresh")
    finally:
        main._odds_lock.release()
    assert response.status_code == 409 and "andamento" in response.json()["detail"]


def test_id_de_card_malformado_responde_422(client):
    body = {"card_id": "abc", "kind": "simulado", "stake": 1}  # corpo válido: só o id está malformado
    assert client.post("/api/bets", json=body).status_code == 422


def test_tracker_so_fecha_no_botao_ou_na_tarefa_diaria(client):
    from src import daily_update
    from src.betting import tracker

    history = service.load_context(main.db_path())["history"]
    game = history.sort_values("game_date").iloc[-1]  # jogo já no box score, de um dia anterior
    day = game["game_date"].date().isoformat()
    bet = dict(game_date=day, game_key=f"{day}:x", matchup="m", kind="simulado", bet_type="player",
               market="pts", side="Over", line=0.5, selection="x", player_id=int(game["player_id"]),
               team=game["team"], probability=0.6, stake=1, odds=2.0)  # fmt: skip
    tracker.add_bet(main.tracker_path(), bet)
    client.get("/api/board"), client.get("/api/overview"), client.get("/api/bets/metrics")
    assert client.get("/api/bets").json()[0]["status"] == "pendente"  # abrir telas não grava resultado
    assert client.post("/api/bets/settle").json() == {"settled": 1}  # botão "liquidar"
    assert client.get("/api/bets").json()[0]["result_value"] == game["pts"]
    assert client.post("/api/bets/settle").json() == {"settled": 0}  # nada fica para fechar de novo

    tracker.add_bet(main.tracker_path(), bet | {"kind": "apostado"})  # a tarefa diária também fecha
    today = service.today_et().isoformat()
    assert daily_update._settle_tracker(main.db_path(), today) == 1


def test_painel_de_modelos_so_confere_no_botao_liquidar(client):
    from src.ml import tracking
    from tests.test_ml_tracking import VERSIONS, _card

    game = service.load_context(main.db_path())["history"].sort_values("game_date").iloc[-1]
    day = game["game_date"].date().isoformat()
    card = _card(player_id=int(game["player_id"]), team=game["team"], game_key=f"{day}:x", line=0.5)
    memory = tracking.predictions_path(main.tracker_path())
    tracking.record_predictions(memory, [card], day, VERSIONS)
    client.get("/api/ml/performance")  # abrir o painel não grava resultado
    assert tracking.load_predictions(memory)["status"].eq("pendente").all()
    client.post("/api/bets/settle")  # o botão "liquidar" confere as previsões também
    settled = tracking.load_predictions(memory).set_index("game_key").loc[f"{day}:x"]
    assert settled["status"] == "liquidada" and settled["actual"] == game["pts"]


def test_api_inicia_o_monitor_de_jogos(client, monkeypatch):
    started = []

    class FakeSync:
        def __init__(self, db, keys):
            started.append(db)

        def start(self):
            return self

        def stop(self):
            started.append("parado")

    monkeypatch.setattr(main, "SeasonSync", FakeSync)
    monkeypatch.setenv("NBA_AUTO_SYNC", "1")
    with TestClient(main.app):
        assert started == [main.db_path()]
    assert started[-1] == "parado"
    monkeypatch.setenv("NBA_AUTO_SYNC", "0")  # testes e execuções pontuais: sem monitor
    with TestClient(main.app):
        pass
    assert started == [main.db_path(), "parado"]


def test_segmentadores_do_tracker_valem_para_a_lista_e_as_metricas(client):
    from src.betting import tracker

    common = dict(matchup="m", kind="simulado", side="Over", line=9.5, probability=0.6, stake=1, odds=2.0)
    for i, (day, market) in enumerate(
        [("2026-12-24", "pts"), ("2026-12-25", "reb"), ("2026-12-26", "total"), ("2026-12-26", "pra")]
    ):
        kind = "game" if market == "total" else "player"
        tracker.add_bet(
            main.tracker_path(),
            common
            | dict(game_date=day, game_key=f"{day}:{i}", market=market, bet_type=kind, selection=f"J{i}"),
        )

    def found(**params):
        listed = [b["market"] for b in client.get("/api/bets", params=params).json()]
        metrics = client.get("/api/bets/metrics", params=params | {"focus": "simulado"}).json()
        assert sorted(listed) == sorted(g["market"] for g in metrics["by_market"])
        assert metrics["by_kind"].get("simulado", {"bets": 0})["bets"] == len(listed)
        return listed

    assert found() == ["pts", "reb", "total", "pra"]
    assert found(start="2026-12-25", end="2026-12-25") == ["reb"]  # os dois extremos contam
    assert found(start="2026-12-25") == ["reb", "total", "pra"]
    assert found(market="outros") == ["total", "pra"]
    assert found(market=["pts", "outros"], end="2026-12-24") == ["pts"]
    assert found(start="2026-12-30") == []
    tracker.add_bet(
        main.tracker_path(),
        common | dict(game_date="2026-12-27", game_key="2026-12-27:9", market="ast", bet_type="player",
                      selection="J9", side="Under", odds=2.4),
    )  # fmt: skip
    assert found(side="Under") == ["ast"] and found(group="Alto risco") == ["ast"]
    assert found(group="Esperado", side="Over", end="2026-12-24") == ["pts"]
    assert found(group=["Vantagem", "Sem vantagem"]) == []
    for unknown in ({"market": "xyz"}, {"group": "xyz"}, {"side": "xyz"}):
        assert client.get("/api/bets", params=unknown).status_code == 422
    assert client.get("/api/bets/metrics", params={"start": "ontem"}).status_code == 422
