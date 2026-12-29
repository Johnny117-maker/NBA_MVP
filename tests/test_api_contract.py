"""Contrato API × web: cada resposta traz todo campo obrigatório (sem `?`) dos tipos TypeScript.

As chaves são copiadas à mão dos tipos em web/src (não há parser de TS). Ao mudar um tipo lá ou um
payload aqui, atualize o conjunto correspondente. Campos opcionais do TS (`campo?:`) ficam de fora.
"""

import pandas as pd

from api import main
from src.betting import external_picks, service, tracker
from src.live_providers import ApiKeys, FeedClient
from src.ml import tracking
from tests.test_api import TODAY, client  # noqa: F401  (fixture: banco temporário e segredos isolados)

# web/src/lib/api.ts — Card (sem raw_probability, calibrated e model, opcionais)
CARD = {
    "id", "type", "bet_type", "game_key", "matchup", "tipoff", "player_id", "selection", "team",
    "opponent", "market", "market_label", "side", "line", "line_source", "odds", "bookmaker",
    "quote_updated_at", "fair_probability", "projection", "low", "high", "difference", "probability",
    "push_probability", "implied_probability", "edge", "expected_value", "grade", "confidence", "risks",
    "reasons", "expected_minutes", "injury_status", "rest_days", "profile", "line_movement",
    "hit_probability", "top_pick_eligible", "top_pick",
}  # fmt: skip
# web/src/lib/api.ts — Profile e RecentGame
PROFILE = {
    "season", "season_games", "season_mean", "season_median", "last5", "last10", "last15", "std",
    "consistency", "minutes_last10", "usage_last10", "vs_opponent_mean", "vs_opponent_games", "recent",
}  # fmt: skip
RECENT_GAME = {"date", "opponent", "value", "minutes"}
# web/src/lib/api.ts — Card.line_movement
LINE_MOVEMENT = {"first_line", "last_line", "first_odds", "last_odds", "moved"}
# web/src/lib/api.ts — GameRow, GameProjection, TeamBrief
GAME_ROW = {
    "game_key", "home", "away", "state", "tipoff", "home_score", "away_score", "open_for_bets",
    "projection", "rest", "home_team", "away_team", "injuries", "head_to_head", "opportunities",
    "best_expected_value", "avoid_reasons", "odds_available",
}  # fmt: skip
GAME_PROJECTION = {
    "home_win_probability", "away_win_probability", "home_points", "away_points", "margin", "total",
    "margin_sigma", "total_sigma", "confidence", "history_age_days", "factors",
}  # fmt: skip
TEAM_BRIEF = {
    "team", "record", "last10", "home_record", "away_record", "ortg", "drtg", "net", "net_last10",
    "pace", "form",
}  # fmt: skip
HEAD_TO_HEAD = {"date", "season", "home", "pts", "opp_pts", "win"}
# web/src/lib/api.ts — DataStatus e Board
DATA_STATUS = {
    "odds_available", "odds_count", "odds_sources", "injury_bulletin_ok", "injury_updated_at",
    "history_last_game",
    "history_rows", "prop_calibration", "predictions_saved", "engine_ready", "min_reading_probability",
}  # fmt: skip
PROP_CALIBRATION = {"intercept", "slope", "n", "start", "end"}
BOARD = {"day", "generated_at", "games", "cards", "readings", "line_alerts", "data_status"}
# web/src/app/page.tsx — Overview e GameLite (GameLite é subconjunto de GameRow)
OVERVIEW = {
    "day", "games", "open_games", "grade_counts", "top_opportunities", "readings", "line_alerts", "data",
    "tracker",
}  # fmt: skip
OVERVIEW_TRACKER = {"bets", "settled", "roi", "win_rate", "profit"}
# web/src/app/jogadores/page.tsx — PlayerRow
PLAYER_ROW = {"player_id", "player_name", "team", "games"}
# web/src/components/player-detail.tsx — PlayerDetail
PLAYER_DETAIL = {
    "player_id", "player_name", "team", "market", "market_label", "markets", "profile", "projection",
    "hit_rates", "comparison", "opponent", "games", "filter_options", "defenses", "injuries",
    "injury_updated_at",
}  # fmt: skip
DEFENSE = {"allowed", "last10", "rank", "vs_league"}
# web/src/app/painel/page.tsx — Panel e PanelRow
PANEL = {"rows", "highlights", "data_status"}
PANEL_ROW = {
    "player_id", "player_name", "team", "matchup", "opponent", "injury_status", "market", "market_label",
    "line", "sides", "values", "mean", "over", "under", "defense",
}  # fmt: skip
# web/src/components/shot-map.tsx — ShotMapData
SHOT_MAP = {"season", "last_game", "shots", "types"}
PLAYER_PROJECTION = {
    "mean", "minutes", "line", "line_source", "over", "under", "raw_over", "low", "high", "model",
}  # fmt: skip
TEAMMATE = {"player_id", "player_name", "missed", "minutes"}
HIT_RATE = {"window", "games", "over", "under", "push", "mean", "median"}
RECENT_GAME_DETAIL = RECENT_GAME | {"is_home", "fgm", "fga", "fg3m", "fg3a", "ftm", "fta"}
# web/src/components/source-comparison.tsx — Comparison
COMPARISON = {"sides", "pick", "note", "risks"}
COMPARISON_SIDE = {"market", "two_sided", "average", "odds", "bookmaker"}
# web/src/components/shot-zones.tsx — ShotZones
SHOTS = {"season", "games", "attempts", "zones", "opponent", "matchup_total", "free_throws"}
ZONE = {
    "shot_zone_basic", "zone_label", "attempts", "makes", "points", "fg_pct", "frequency", "points_share",
    "points_per_shot", "league_fg_pct", "diff_fg_pct", "shrunk_fg_pct", "points_per_game",
}  # fmt: skip
# web/src/app/props/page.tsx — Leader
LEADER = {
    "player_id", "player_name", "team", "games", "season_mean", "last5", "last10", "std", "consistency",
    "minutes",
}  # fmt: skip
# web/src/app/times/page.tsx — TeamRow
TEAM_ROW = TEAM_BRIEF | {"pts_per_game", "opp_pts_per_game", "games"}
# web/src/app/tracker/page.tsx — Bet, Metrics e Group
BET = {
    "id", "game_date", "matchup", "kind", "market", "side", "line", "selection", "odds", "bookmaker",
    "probability", "expected_value", "stake", "status", "result_value", "profit", "closing_odds",
    "closing_minutes",
}  # fmt: skip
GROUP = {
    "bets", "settled", "wins", "win_rate", "staked", "profit", "roi", "avg_odds", "avg_expected_value",
}  # fmt: skip
METRICS = {"by_kind", "by_market", "by_odds_band", "by_player", "cumulative", "clv", "without_close"}
CUMULATIVE = {"kind", "n", "date", "profit"}
CLV = {"bets", "average", "no_vig"}
# web/src/app/multiplas/page.tsx — ParlayResult
PARLAY = {
    "legs", "combined_odds", "independent_probability", "joint_probability", "correlation_effect",
    "expected_value", "average_single_ev", "potential_return", "stake", "risk", "pairs", "redundancies",
    "notes",
}  # fmt: skip
PARLAY_PAIR = {"a", "b", "rho", "common_games"}
# web/src/app/modelos/page.tsx — Performance (relatório de calibração, não o do motor de ML)
MODEL_REPORT = {"props", "prop_calibration", "team", "player_training", "roi_note"}
MODEL_SCORE = {
    "n", "brier", "brier_reference", "log_loss", "over_rate", "mean_probability", "calibration",
}  # fmt: skip
# web/src/lib/ml.ts — ProspectiveMarket e Performance.prospective (first_day, last_day, note opcionais)
PROSPECTIVE = {"recorded", "settled", "markets", "shadow"}
SHADOW_ROW = {
    "idea", "market", "n", "games", "log_loss_served", "log_loss_shadow", "difference", "ci95", "verdict",
}  # fmt: skip
PROSPECTIVE_MARKET = {
    "market", "settled", "decided", "mae", "hit_rate", "mean_probability", "brier", "priced", "roi_flat",
    "source", "brier_priced", "brier_book", "alert", "alert_gap", "alert_n",
}  # fmt: skip


def _has(obj: dict, keys: set[str], name: str) -> None:
    missing = keys - obj.keys()
    assert not missing, f"{name}: a API não devolve {sorted(missing)} (obrigatório no tipo TS)"


def _card(card: dict) -> None:
    _has(card, CARD, "Card")
    if card["profile"] is not None:
        _has(card["profile"], PROFILE, "Profile")
        for game in card["profile"]["recent"]:
            _has(game, RECENT_GAME, "RecentGame")
    if card["line_movement"] is not None:
        _has(card["line_movement"], LINE_MOVEMENT, "Card.line_movement")


def _game(game: dict) -> None:
    _has(game, GAME_ROW, "GameRow")
    if game["projection"] is not None:
        _has(game["projection"], GAME_PROJECTION, "GameProjection")
    for side in ("home_team", "away_team"):
        if game[side] is not None:
            _has(game[side], TEAM_BRIEF, "TeamBrief")
    for item in game["head_to_head"]:
        _has(item, HEAD_TO_HEAD, "GameRow.head_to_head")


def _data_status(status: dict) -> None:
    _has(status, DATA_STATUS, "DataStatus")
    if status["prop_calibration"] is not None:
        _has(status["prop_calibration"], PROP_CALIBRATION, "DataStatus.prop_calibration")


def test_contrato_do_quadro(client):  # noqa: F811
    board = client.get("/api/board").json()
    _has(board, BOARD, "Board")
    assert board["cards"] and board["games"]  # sem eles o teste não conferiria nada aninhado
    for card in board["cards"] + board["readings"]:
        _card(card)
    assert any(c["profile"] for c in board["cards"])
    for game in board["games"]:
        _game(game)
    _data_status(board["data_status"])


def test_contrato_dos_jogos_e_da_analise(client):  # noqa: F811
    games = client.get("/api/games").json()
    assert games
    for game in games:
        _game(game)
    detail = client.get(f"/api/games/{games[0]['game_key']}").json()
    _game(detail)  # web/src/app/analise/page.tsx — GameDetail = GameRow & { cards; readings }
    assert detail["home_team"] and detail["head_to_head"]
    for card in detail["cards"] + detail["readings"]:
        _card(card)


def test_contrato_da_visao_geral(client):  # noqa: F811
    card = next(c for c in client.get("/api/board").json()["cards"] if c["odds"])
    client.post("/api/bets", json={"card_id": card["id"], "kind": "simulado", "stake": 1})
    overview = client.get("/api/overview").json()
    _has(overview, OVERVIEW, "Overview")
    _data_status(overview["data"])
    for item in overview["top_opportunities"]:
        _card(item)
    assert overview["tracker"]
    for group in overview["tracker"].values():
        _has(group, OVERVIEW_TRACKER, "Overview.tracker")


def test_contrato_de_jogadores_e_times(client):  # noqa: F811
    found = client.get("/api/players", params={"q": "jogador", "limit": 40}).json()
    assert found
    for row in found:
        _has(row, PLAYER_ROW, "PlayerRow")
    detail = client.get("/api/players/1", params={"market": "pts", "line": 17.5}).json()
    _has(detail, PLAYER_DETAIL, "PlayerDetail")
    _has(detail["profile"], PROFILE, "Profile")
    _has(detail["projection"], PLAYER_PROJECTION, "PlayerDetail.projection")
    for row in detail["hit_rates"]:
        _has(row, HIT_RATE, "PlayerDetail.hit_rates")
    for row in detail["profile"]["recent"]:
        _has(row, RECENT_GAME_DETAIL, "RecentGame (detalhe)")
    for row in detail["games"]:
        _has(row, RECENT_GAME_DETAIL | {"rest_days", "absent"}, "PlayerDetail.games")
    _has(
        detail["filter_options"],
        {"opponents", "teammates", "teams", "past_seasons"},
        "PlayerDetail.filter_options",
    )
    for row in detail["filter_options"]["teammates"]:
        _has(row, TEAMMATE, "PlayerDetail.filter_options.teammates")
    _has(detail["comparison"], COMPARISON, "Comparison")
    assert detail["comparison"]["sides"]
    for row in detail["comparison"]["sides"].values():
        _has(row, COMPARISON_SIDE, "Comparison.sides")
    for row in detail["defenses"].values():
        _has(row, DEFENSE, "PlayerDetail.defenses")
    _has(client.get("/api/players/1/shots").json(), SHOTS, "ShotZones")
    _has(client.get("/api/players/1/shot-map").json(), SHOT_MAP, "ShotMapData")
    panel = client.get("/api/props/panel").json()
    _has(panel, PANEL, "Panel")
    _data_status(panel["data_status"])
    assert panel["rows"] and panel["highlights"].keys() == {"Over", "Under"}
    for row in panel["rows"]:
        _has(row, PANEL_ROW, "PanelRow")
        _has(row["defense"], DEFENSE, "PanelRow.defense")
        for side in row["sides"].values():
            _has(side, {"odds", "bookmaker", "hit_probability"}, "PanelRow.sides")
    leaders = client.get("/api/players/leaders", params={"market": "pts", "min_games": 5, "limit": 40}).json()
    assert leaders
    for row in leaders:
        _has(row, LEADER, "Leader")
    teams = client.get("/api/teams").json()
    assert teams
    for row in teams:
        _has(row, TEAM_ROW, "TeamRow")


def test_contrato_do_tracker(client):  # noqa: F811
    card = next(c for c in client.get("/api/board").json()["cards"] if c["odds"])
    bet_id = client.post("/api/bets", json={"card_id": card["id"], "kind": "apostado", "stake": 10}).json()[
        "id"
    ]
    client.patch(f"/api/bets/{bet_id}", json={"closing_odds": 1.85})  # para o CLV não vir nulo
    # Aposta num jogo já no box score: liquidada, preenche a curva acumulada.
    game = service.load_context(main.db_path())["history"].sort_values("game_date").iloc[-1]
    day = game["game_date"].date().isoformat()
    bet = dict(game_date=day, game_key=f"{day}:x", matchup="m", kind="simulado", bet_type="player",
               market="pts", side="Over", line=0.5, selection="x", player_id=int(game["player_id"]),
               team=game["team"], probability=0.6, stake=1, odds=2.0)  # fmt: skip
    tracker.add_bet(main.tracker_path(), bet)
    # web/src/app/tracker/page.tsx — api.post<{ settled: number }>
    _has(client.post("/api/bets/settle").json(), {"settled"}, "settle")
    bets = client.get("/api/bets").json()
    assert bets
    for bet in bets:
        _has(bet, BET, "Bet")
    metrics = client.get("/api/bets/metrics").json()
    _has(metrics, METRICS, "Metrics")
    for group in metrics["by_kind"].values():
        _has(group, GROUP, "Metrics.by_kind")
    for key, extra in (("by_market", "market"), ("by_odds_band", "band"), ("by_player", "player")):
        assert metrics[key]
        for group in metrics[key]:
            _has(group, GROUP | {extra}, f"Metrics.{key}")
    assert metrics["cumulative"]
    for point in metrics["cumulative"]:
        _has(point, CUMULATIVE, "Metrics.cumulative")
    _has(metrics["clv"], CLV, "Metrics.clv")


def test_contrato_da_multipla(client):  # noqa: F811
    cards = [c for c in client.get("/api/board").json()["cards"] if c["side"] == "Over"]
    body = {"card_ids": [c["id"] for c in cards], "stake": 10, "max_legs": 6}
    result = client.post("/api/parlay", json=body).json()
    _has(result, PARLAY, "ParlayResult")
    assert result["pairs"]
    for pair in result["pairs"]:
        _has(pair, PARLAY_PAIR, "ParlayResult.pairs")


def test_contrato_da_atualizacao_de_odds(client, monkeypatch):  # noqa: F811
    # Sem rede: as consultas à The Odds API são trocadas por respostas vazias.
    monkeypatch.setattr(main, "load_api_keys", lambda: ApiKeys(odds="chave-de-teste"))
    monkeypatch.setattr(main, "fetch_game_odds", lambda _client: [])
    monkeypatch.setattr(main, "fetch_prop_odds", lambda _client, _key: [])
    result = client.post("/api/odds/refresh").json()
    # web/src/app/betting/page.tsx — api.post<{ quotes: number; errors: string[] }>
    _has(result, {"quotes", "errors"}, "odds/refresh")


def test_contrato_do_relatorio_de_calibracao(client):  # noqa: F811
    report = client.get("/api/model/performance").json()
    _has(report, MODEL_REPORT, "modelos/Performance")
    _has(report["props"], {"available"}, "modelos/Performance.props")
    for score in [report["props"].get("overall"), *report["props"].get("by_market", {}).values()]:
        if score is not None:
            _has(score, MODEL_SCORE, "modelos/Score")
    if report["prop_calibration"] is not None:
        _has(report["prop_calibration"], PROP_CALIBRATION, "modelos/Performance.prop_calibration")
    if report["team"] is not None:
        _has(report["team"], {"games"}, "modelos/Performance.team")
    if report["player_training"] is not None:
        _has(
            report["player_training"],
            {"trained_at", "rows", "metrics"},
            "modelos/Performance.player_training",
        )


def test_contrato_do_motor_de_ml_sem_experimento(client, tmp_path, monkeypatch):  # noqa: F811
    # Sem report.json: forma "indisponível". Os campos obrigatórios do experimento em
    # web/src/lib/ml.ts (created_at, data, markets...) só vêm com artefatos de treino.
    monkeypatch.setenv("NBA_ML_DIR", str(tmp_path / "ml"))
    perf = client.get("/api/ml/performance").json()
    assert perf["available"] is False
    _has(perf, {"available", "prospective"}, "ml/Performance (indisponível)")
    _has(perf["prospective"], PROSPECTIVE, "Performance.prospective")
    errors = client.get("/api/ml/errors").json()
    assert errors["available"] is False
    _has(errors, {"available"}, "ErrorReport (indisponível)")


def test_contrato_do_desempenho_prospectivo(client, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("NBA_ML_DIR", str(tmp_path / "ml"))
    card = {
        "id": "c1", "game_key": "2026-12-01:AAA:BBB", "bet_type": "player", "selection": "J1", "player_id": 7,
        "team": "AAA", "opponent": "BBB", "market": "pts", "market_label": "Pontos", "side": "Over",
        "line": 20.5, "projection": 22.0, "probability": 0.58, "odds": 1.9, "bookmaker": "Casa",
    }  # fmt: skip
    memory = tracking.predictions_path(main.tracker_path())
    tracking.record_predictions(memory, [card], "2026-12-01", {})
    history = pd.DataFrame({"player_id": [7], "game_date": pd.to_datetime(["2026-12-01"]), "pts": [25.0]})
    tracking.settle_predictions(memory, history, history.iloc[:0], TODAY.isoformat())
    prospective = client.get("/api/ml/performance").json()["prospective"]
    _has(prospective, PROSPECTIVE, "Performance.prospective")
    assert prospective["markets"]
    for market in prospective["markets"]:
        _has(market, PROSPECTIVE_MARKET, "ProspectiveMarket")


def test_contrato_do_comparativo(client, monkeypatch):  # noqa: F811
    # web/src/app/comparativo/page.tsx — Comparison, Source, Summary, Day e Pick
    day = (TODAY - pd.Timedelta(days=1)).isoformat()
    tier = {"picks": 2, "hits": 1, "profit": -0.1, "priced": 2}
    record = {
        "dailyResults": [{"date": day, "picksSettled": 2, "hits": 1, "profit": -0.1}],
        "goodPicks": tier, "marginalPicks": tier, "recentGoodPicks": [],
        "byStat": [{**tier, "statType": "PtsReb", "label": "PTS+REB"}],
    }  # fmt: skip
    pick = {
        "playerName": "J1", "teamAbbr": "AAA", "opponentAbbr": "BBB", "statType": "PtsReb", "line": 20.5,
        "direction": "Over", "outcome": "pending", "odds": -110,
    }  # fmt: skip
    board = {"slateDate": TODAY.isoformat(), "picks": [pick]}
    monkeypatch.setattr(FeedClient, "get", lambda _s, _p, url, **_k: record if "record" in url else board)
    monkeypatch.setattr(external_picks, "_lazyedge_day", lambda *_args: None)
    monkeypatch.setattr(external_picks, "_lazyedge", lambda *_args: [])
    report = client.get("/api/external-picks").json()
    _has(report, {"sources", "curve", "today"}, "comparativo/Comparison")
    assert [s["key"] for s in report["sources"]] == ["nosso", "proplab", "lazyedge"]
    for source in report["sources"]:
        _has(source, {"key", "name", "url", "error", "daily", "same_days", "season"}, "Source")
        for period in ("same_days", "season"):
            _has(source[period], {"days", "since", "settled", "wins", "win_rate", "profit", "roi"}, "Summary")
    _has(report["sources"][1]["daily"][0], {"date", "settled", "wins", "staked", "profit"}, "Day")
    _has(
        report["today"][1]["picks"][0],
        {"selection", "matchup", "market", "side", "line", "odds", "status"},
        "Pick",
    )
    # web/src/components/external-source.tsx — SourceReport, Row e ExternalPick
    page = client.get("/api/external-picks/proplab").json()
    _has(
        page,
        {"name", "url", "error", "exchange_fee", "season", "daily", "tables", "picks", "games"},
        "SourceReport",
    )
    _has(
        page["tables"][0]["rows"][0],
        {"label", "settled", "wins", "win_rate", "profit", "roi", "price", "roi_after_fee"},
        "Row",
    )
    _has(
        page["picks"][0],
        {"date", "selection", "matchup", "market", "side", "line", "odds", "group", "probability", "status",
         "value", "profit"},
        "ExternalPick",
    )  # fmt: skip
    assert client.get("/api/external-picks/outra").status_code == 422
    # web/src/app/lazyedge-betting/page.tsx — Report
    page = client.get("/api/external-picks/lazyedge/board", params={"day": day}).json()
    _has(
        page,
        {"error", "day", "today", "first", "exchange_fee", "cards", "indicated", "best", "rule", "tables"},
        "lazyedge-betting/Report",
    )
    assert page["day"] == day and page["cards"] == [] and page["indicated"]["ci95"] is None
    _has(
        page["indicated"],
        {"settled", "wins", "win_rate", "price", "roi_after_fee", "days", "said"},
        "indicated",
    )
    assert [b["key"] for b in page["best"]] == ["balance", "hit", "edge"]
    _has(page["best"][0]["rows"][0], {"label", "settled", "win_rate", "price", "roi", "ci95"}, "best")
    _has(page["rule"], {"settled", "win_rate", "said", "ci95", "chance", "odds", "first", "picks"}, "rule")
    assert client.get("/api/external-picks/lazyedge/board", params={"day": "ontem"}).status_code == 422
