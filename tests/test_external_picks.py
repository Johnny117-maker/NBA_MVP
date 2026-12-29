"""Comparativo com ferramentas externas: mesmos dias, guarda dos dias fechados e fonte fora do ar."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from io import StringIO

import pandas as pd
import pytest
import requests

from src.betting import external_picks, tracker
from src.live_providers import FeedClient, ProviderError
from tests.test_api import TODAY, client  # noqa: F401  (fixture: banco temporário e segredos isolados)

RECORD = {
    "dailyResults": [
        {"date": "2026-12-26", "picksSettled": 12, "hits": 9, "profit": 4},
        {"date": "2026-12-25", "picksSettled": 10, "hits": 5, "profit": -1.4},
        {"date": "2026-12-23", "picksSettled": 13, "hits": 4, "profit": -6.2},
    ],
    "goodPicks": {"picks": 10, "hits": 4, "profit": -3.0, "priced": 8},
    "marginalPicks": {"picks": 25, "hits": 14, "profit": 1.0, "priced": 25},
    "byStat": [
        {"statType": "PtsReb", "label": "PTS+REB", "picks": 35, "hits": 18, "profit": -2.0, "priced": 33}
    ],
    "recentGoodPicks": [
        {"date": "2026-12-20", "playerName": "Jalen Green", "stat": "Rebounds", "direction": "Under",
         "line": 4.5, "rating": "Good", "outcome": "hit", "odds": -159},
    ],
}  # fmt: skip
PICK = {
    "playerName": "Austin Reaves", "teamAbbr": "LAL", "opponentAbbr": "MEM", "statType": "Points",
    "line": 28.5, "direction": "Under", "outcome": "pending", "odds": -116, "ratingLabel": "PREMIUM",
}  # fmt: skip
YESTERDAY = {**PICK, "statType": "Stocks", "outcome": "miss", "actualValue": 30, "ratingLabel": "STANDARD"}
BOARD = {
    "slateDate": "2026-12-27", "picks": [PICK], "lastResults": {"date": "2026-12-26", "picks": [YESTERDAY]},
}  # fmt: skip
FREE = {
    "player": "Jake LaRavia", "team": "LAL", "matchup": "NO @ LAL", "stat": "reb", "line": 5.5,
    "side": "under", "our_chance": 0.69, "trading_at": 0.625, "part": "expected to hit", "phase": "pregame",
}  # fmt: skip
SEALS = {"seals": [
    {"id": 3, "sport": "NBA", "open": True, "window_start": "2026-12-28T00:00:00+00:00"},  # noite do dia 27
    {"id": 2, "sport": "NFL", "open": True, "window_start": "2026-12-27T18:00:00+00:00"},
    {"id": 1, "sport": "NBA", "open": True, "window_start": "2026-12-27T00:00:00+00:00"},  # noite do dia 26
]}  # fmt: skip


def _rung(player: str, stat: str, line: float, over: float, chance: float) -> dict:
    return {
        "player": player, "team": "LAL", "stat": stat, "line": line, "market_over": over, "p_over": chance,
    }  # fmt: skip


SEALED = {
    "away": "MEM", "home": "LAL",
    "props": [
        _rung("Jake LaRavia", "reb", 3.5, 0.7, 0.8), _rung("Jake LaRavia", "reb", 5.5, 0.4, 0.25),
        _rung("Austin Reaves", "pts", 24.5, 0.45, 0.6), _rung("Austin Reaves", "stl", 0.5, 0.5, 0.6),
        _rung("Sem Preço", "pts", 9.5, None, 0.6),
    ],
}  # fmt: skip
GAMES = """game_date,away_team,home_team,away_pts,home_pts,our_pick,our_pick_pct,pick_result,favorite_result,\
spread_pick,spread_pick_line,spread_result,total_close,total_pick,total_result
2026-12-25,SA,NY,93,91,SA,59,won,lost,NY,4.5,won,,over,
2026-12-26,MEM,LAC,122,100,MEM,81,won,won,MEM,-9.5,lost,222,under,push
""".replace("\\\n", "")
STATS = {"ast": {"n": 93, "won": 40, "avg_price": 0.5}, "reb": {"n": 200, "won": 125, "avg_price": 0.6}}
PROPS = {
    "2026-12-26": {"n": 293, "won": 165, "avg_price": 0.568, "by_stat": STATS},
    "2026-12-25": {"n": 202, "won": 123, "avg_price": 0.577},
    "2026-12-10": {"n": 170, "won": 96, "avg_price": 0.56},
}
PARTIAL = "2026-12-10"  # um jogo ficou sem nota


class Reply:
    def __init__(self, day: str | None, rows: object = None):
        props = PROPS.get(day)
        games = 8 if props else 0
        graded = games - (day == PARTIAL)
        text = json.dumps(
            {"totals": {"games": games, "graded": graded, "props_main": props}} if day else rows
        )
        self.payload = {"result": {"content": [{"type": "text", "text": text}]}}

    def raise_for_status(self) -> None: ...

    def json(self) -> dict:
        return self.payload


@pytest.fixture
def sources(monkeypatch):
    """Fontes de mentira: devolve os dias pedidos ao LazyEdge."""
    asked: list[str] = []

    def get(_self, _provider, url, **_kwargs):
        if url.endswith(".csv"):
            return pd.read_csv(StringIO(GAMES), dtype=str, keep_default_na=False)
        if url == external_picks.LAZYEDGE_SEALS_URL:
            return SEALS
        if url.endswith("/file"):
            seal = next(s for s in SEALS["seals"] if f"/{s['id']}/" in url)
            return {"games": [SEALED | {"start": seal["window_start"]}]}
        return RECORD if url.endswith("track-record") else BOARD

    def post(_url, **kwargs):
        call = kwargs["json"]["params"]
        if call["name"] == "nba_props":
            assert call["arguments"]["limit"] == 60  # sem limite, a fonte corta em 25
            no_market = {"player": "Sem Linha", "stat": "pts", "phase": "pregame"}
            return Reply(None, [FREE, {**FREE, "player": "Em Quadra", "phase": "live"}, no_market])
        asked.append(call["arguments"]["date"])
        return Reply(asked[-1])

    monkeypatch.setattr(FeedClient, "get", get)
    monkeypatch.setattr(external_picks.requests, "post", post)
    return asked


def _bet(path, day: str, player: int, status: str, profit: float | None) -> None:
    bet = {
        "game_date": day, "game_key": f"{day}:AAA:BBB", "matchup": "AAA @ BBB", "bet_type": "player",
        "market": "pts", "side": "Under", "line": 10.5, "selection": f"J{player}", "player_id": player,
        "odds": 1.5, "probability": 0.7, "stake": 1.0,
    }  # fmt: skip
    assert tracker.add_auto_bets(path, [bet], 10, 10) == 1
    with tracker.connect(path) as connection:
        connection.execute(
            "UPDATE bets SET status=?, profit=? WHERE player_id=? AND game_date=?",
            (status, profit, player, day),
        )


def test_compara_so_os_dias_em_que_as_automaticas_fecharam(tmp_path, sources):
    path = tmp_path / "bt.sqlite"
    _bet(path, "2026-12-25", 1, "ganha", 0.5)
    _bet(path, "2026-12-26", 2, "perdida", -1.0)
    _bet(path, "2026-12-26", 3, "anulada", 0.0)  # não entra no total apostado
    _bet(path, "2026-12-27", 4, "pendente", None)
    report = external_picks.comparison(tmp_path / "nba.db", path, date(2026, 12, 27))
    ours, proplab, lazyedge = report["sources"]
    assert ours["same_days"] | {"roi": None} == {
        "days": 2, "since": "2026-12-25", "settled": 2, "wins": 1, "win_rate": 0.5, "profit": -0.5,
        "roi": None,
    }  # fmt: skip
    assert ours["same_days"]["roi"] == pytest.approx(-0.25)
    assert (proplab["same_days"]["wins"], proplab["same_days"]["settled"]) == (14, 22)
    assert proplab["same_days"]["profit"] == pytest.approx(2.6)
    assert (proplab["season"]["settled"], proplab["season"]["days"]) == (35, 3)  # 23/12 só na temporada
    assert [row["date"] for row in report["curve"]] == ["2026-12-25", "2026-12-26"]
    assert report["curve"][-1]["proplab"] == pytest.approx(proplab["same_days"]["roi"])
    assert [p["selection"] for p in report["today"][0]["picks"]] == ["J4"]
    proplab_today, lazyedge_today = (block["picks"] for block in report["today"][1:])
    assert [(p["selection"], p["market"], p["odds"], p["profit"]) for p in proplab_today] == [
        ("Austin Reaves", "Pontos", 1.86, None)
    ]
    assert [(p["selection"], p["side"], p["odds"]) for p in lazyedge_today] == [
        ("Jake LaRavia", "Under", 1.6)
    ]
    assert lazyedge["error"] is None


def test_lazyedge_guarda_o_dia_com_nota_e_repete_so_o_recente(tmp_path, sources):
    db, today = tmp_path / "nba.db", date(2026, 12, 28)
    days, error = external_picks.lazyedge_days(db, "2026-12-20", today)
    assert error is None and [d["date"] for d in days] == ["2026-12-25", "2026-12-26"]
    assert days[1]["profit"] == pytest.approx(165 / 0.568 - 293)
    assert len(sources) == 8
    sources.clear()
    external_picks.lazyedge_days(db, "2026-12-20", today)
    assert sources == ["2026-12-27"]  # sem nota ainda: pode ser só atraso


def test_lazyedge_dia_com_jogo_sem_nota_so_conta_depois_de_fechado(tmp_path, sources):
    db = tmp_path / "nba.db"
    assert external_picks.lazyedge_days(db, PARTIAL, date(2026, 12, 11)) == ([], None)
    days, _ = external_picks.lazyedge_days(db, PARTIAL, date(2026, 12, 13))
    assert [(d["date"], d["settled"]) for d in days] == [(PARTIAL, 170)]


def test_lazyedge_respeita_o_limite_por_visita(tmp_path, sources):
    external_picks.lazyedge_days(tmp_path / "nba.db", "2026-10-20", date(2026, 12, 27))
    assert len(sources) == external_picks.LAZYEDGE_DAYS_PER_VISIT and min(sources) == "2026-12-02"


def test_fonte_fora_do_ar_vira_aviso(client, monkeypatch):  # noqa: F811
    def down(*_args, **_kwargs):
        raise ProviderError("PropLab: HTTP 503.")

    def offline(*_args, **_kwargs):
        raise requests.ConnectionError

    monkeypatch.setattr(FeedClient, "get", down)
    monkeypatch.setattr(external_picks.requests, "post", offline)
    ours, proplab, lazyedge = client.get("/api/external-picks").json()["sources"]
    assert ours["error"] is None and proplab["error"] == "PropLab: HTTP 503."
    assert "sem resposta" in lazyedge["error"] and lazyedge["same_days"]["days"] == 0


def test_formato_novo_nao_derruba_a_pagina(client, monkeypatch):  # noqa: F811
    def other(*_args, csv=False, **_kwargs):
        return pd.DataFrame({"outro": ["1"]}) if csv else {"outro": 1}

    monkeypatch.setattr(FeedClient, "get", other)
    monkeypatch.setattr(external_picks.requests, "post", lambda *_args, **_kwargs: Reply(TODAY.isoformat()))
    report = client.get("/api/external-picks")
    assert report.status_code == 200 and "formato" in report.json()["sources"][1]["error"]
    for source in external_picks.SOURCES:
        page = client.get(f"/api/external-picks/{source}")
        assert page.status_code == 200 and "formato" in page.json()["error"]


def test_tela_do_proplab_traz_quadro_de_hoje_o_anterior_e_os_premium(tmp_path, sources):
    report = external_picks.source_report(tmp_path / "nba.db", "proplab", date(2026, 12, 27))
    assert [(p["date"], p["group"], p["status"], p["profit"]) for p in report["picks"]] == [
        ("2026-12-27", "Premium", "pendente", None),
        ("2026-12-26", "Standard", "perdida", -1.0),
        ("2026-12-20", "Premium", "ganha", pytest.approx(0.63)),
    ]
    tiers, stats = (table["rows"] for table in report["tables"])
    assert (tiers[0]["label"], tiers[0]["roi"]) == ("Premium", pytest.approx(-3 / 8))  # só os com odd
    assert stats[0]["label"] == "Pontos + Rebotes" and report["error"] is None


def test_tela_do_lazyedge_separa_tipos_taxa_e_jogos(tmp_path, sources):
    report = external_picks.source_report(tmp_path / "nba.db", "lazyedge", date(2026, 12, 28))
    # Sem temporada no banco não há dias; com ela, os tipos somam o que a noite publicou.
    external_picks.lazyedge_days(tmp_path / "nba.db", "2026-12-26", date(2026, 12, 28))
    everything, reb, ast = external_picks._lazyedge_tables(tmp_path / "nba.db", "2026-12-26")[0]["rows"]
    assert (everything["settled"], reb["settled"], ast["settled"]) == (293, 200, 93)
    assert reb["profit"] == pytest.approx(125 / 0.6 - 200)
    assert reb["roi"] - reb["roi_after_fee"] == pytest.approx(external_picks.EXCHANGE_FEE * 0.4)
    winner, favorite, spread, total = report["tables"][-1]["rows"]
    assert (winner["wins"], favorite["wins"], spread["settled"], total["settled"]) == (2, 1, 2, 0)
    assert report["games"][0]["matchup"] == "MEM @ LAC" and report["games"][1]["total_line"] is None


def test_palpite_do_jogo_gratis_fecha_com_o_nosso_box_score(tmp_path, sources, monkeypatch):
    db = tmp_path / "nba.db"
    history = pd.DataFrame(
        [("Jake LaRavia", "LAL", 5.0), ("Outro Nome", "LAL", 9.0)], columns=["player_name", "team", "reb"]
    ).assign(game_date=pd.Timestamp("2026-12-27"), season="2026-27")
    context = {"history": history, "team_table": history.drop_duplicates("team")}
    external_picks.lazyedge_picks(db, "2026-12-27")
    monkeypatch.setattr(external_picks.service, "load_context", lambda _db: context)
    saved = external_picks.get_state(db, external_picks.PICKS_STATE + "lazyedge")
    unknown = next(iter(saved["2026-12-27"].values())) | {"selection": "Nome Diferente"}
    saved["2026-12-27"]["x"] = unknown
    external_picks.set_state(db, external_picks.PICKS_STATE + "lazyedge", saved)
    known, unknown = external_picks.lazyedge_picks(db, "2026-12-28")["2026-12-27"].values()
    assert (known["status"], known["value"]) == ("ganha", 5.0)
    assert unknown["status"] == "pendente"  # nome sem par no banco não vira "não jogou"
    assert external_picks._listed({"k": known})[0]["profit"] == pytest.approx(0.6)


def test_telas_ao_mesmo_tempo_nao_passam_do_limite(tmp_path, sources, monkeypatch):
    monkeypatch.setattr(external_picks, "_season_start", lambda *_args: "2026-10-20")
    with ThreadPoolExecutor(2) as pool:
        list(
            pool.map(
                lambda _: external_picks.source_report(tmp_path / "nba.db", "lazyedge", date(2026, 12, 27)),
                range(2),
            )
        )
    assert external_picks.LAZYEDGE_DAYS_PER_VISIT <= len(sources) < 30


def test_dia_guardado_sem_o_detalhe_por_tipo_e_buscado_de_novo(tmp_path, sources):
    db = tmp_path / "nba.db"
    old = {"settled": 293, "wins": 165, "price": 0.568}
    external_picks.set_state(db, external_picks.LAZYEDGE_STATE, {"2026-12-26": old, "2026-12-25": None})
    external_picks.lazyedge_days(db, "2026-12-25", date(2026, 12, 27))
    assert sources == ["2026-12-26"]
    assert "reb" in external_picks.get_state(db, external_picks.LAZYEDGE_STATE)["2026-12-26"]["stats"]


def test_arquivo_publico_guarda_a_linha_principal_do_dia_encerrado(tmp_path, sources):
    db, feed = tmp_path / "nba.db", FeedClient(tmp_path / "nba.db")
    state = external_picks.PICKS_STATE + "lazyedge"
    external_picks.lazyedge_picks(db, "2026-12-27")  # jogo grátis: LaRavia, rebotes, Under 5,5
    external_picks.lazyedge_sealed(feed, db, "2026-12-27")
    saved = external_picks.get_state(db, state)
    assert [
        (p["selection"], p["side"], p["line"], p["odds"], p["probability"], p["group"], p["matchup"])
        for p in external_picks._listed(saved["2026-12-26"])
    ] == [
        ("Austin Reaves", "Over", 24.5, 2.2222, 0.6, "Alto risco", "MEM @ LAL"),
        ("Jake LaRavia", "Under", 5.5, 1.6667, 0.75, "Esperado", "MEM @ LAL"),
    ]
    assert {p.get("seal") for p in saved["2026-12-27"].values()} == {None}  # a noite de hoje espera
    free = next(iter(saved["2026-12-27"].values()))
    saved["2026-12-27"]["cestas"] = free | {"market": "Cestas de 3"}  # o arquivo não traz: continua
    external_picks.set_state(db, state, saved)
    external_picks.lazyedge_sealed(feed, db, "2026-12-28")
    tonight = external_picks.get_state(db, state)["2026-12-27"].values()
    assert sorted((p["market"], p["odds"]) for p in tonight) == [
        ("Cestas de 3", 1.6), ("Pontos", 2.2222), ("Rebotes", 1.6667),
    ]  # fmt: skip


def test_arquivo_que_falha_nao_perde_os_ja_lidos(tmp_path, sources, monkeypatch):
    db, get = tmp_path / "nba.db", FeedClient.get

    def broken(self, provider, url, **kwargs):
        if "/1/file" in url:
            raise ProviderError("LazyEdge: HTTP 503.")
        return get(self, provider, url, **kwargs)

    monkeypatch.setattr(FeedClient, "get", broken)
    report = external_picks.source_report(db, "lazyedge", date(2026, 12, 28))
    assert "HTTP 503" in report["error"]
    assert {p["seal"] for p in report["picks"] if p["date"] == "2026-12-27"} == {3}


def test_arquivo_sobrescrito_volta_a_ser_lido_e_o_vazio_nao(tmp_path, sources, monkeypatch):
    db, feed, get, asked = tmp_path / "nba.db", FeedClient(tmp_path / "nba.db"), FeedClient.get, []

    def counted(self, provider, url, **kwargs):
        asked.append(url.split("/")[-2])
        reply = get(self, provider, url, **kwargs)
        return {"games": [reply["games"][0] | {"props": []}]} if "/1/file" in url else reply

    monkeypatch.setattr(FeedClient, "get", counted)
    external_picks.lazyedge_sealed(feed, db, "2026-12-28")
    external_picks.lazyedge_sealed(feed, db, "2026-12-28")
    assert [seal for seal in asked if seal.isdigit()] == ["3", "1"]  # cada um só uma vez
    external_picks.set_state(
        db, external_picks.PICKS_STATE + "lazyedge", {}
    )  # outro processo gravou por cima
    external_picks.lazyedge_sealed(feed, db, "2026-12-28")
    assert [seal for seal in asked if seal.isdigit()] == ["3", "1", "3"]


def test_grupo_segue_a_regra_do_lazyedge():
    # Props reais do jogo grátis de 2026-12-28 (chance, preço, grupo publicado), com os casos de fronteira.
    for chance, price, group in [
        (0.678, 0.71, "Esperado"), (0.601, 0.62, "Esperado"), (0.597, 0.53, "Vantagem"),
        (0.532, 0.50, "Vantagem"), (0.565, 0.56, "Sem vantagem"), (0.522, 0.54, "Sem vantagem"),
        (0.571, 0.49, "Alto risco"), (0.401, 0.37, "Alto risco"),
    ]:  # fmt: skip
        assert tracker.pick_group(chance, round(1 / price, 4)) == group
    assert tracker.pick_group(0.585, round(1 / 0.575, 4)) == "Vantagem"  # 1 ponto exato
    assert tracker.pick_group(0.7, None) is None and tracker.pick_group(0.7, float("nan")) is None


def test_betting_intelligence_do_lazyedge(tmp_path, sources, monkeypatch):
    db = tmp_path / "nba.db"
    history = pd.DataFrame(
        [("Jake LaRavia", "2026-12-24", 7.0), ("Jake LaRavia", "2026-12-26", 4.0),
         ("Jake LaRavia", "2026-12-27", 9.0), ("Austin Reaves", "2026-12-26", 1.0)],
        columns=["player_name", "game_date", "reb"],
    ).assign(team="LAL", season="2026-27", opponent="MEM", minutes=30.0, pts=30.0)  # fmt: skip
    history["game_date"] = pd.to_datetime(history["game_date"])
    context = {"history": history, "team_table": history.drop_duplicates("game_date")}
    monkeypatch.setattr(external_picks.service, "load_context", lambda _db: context)
    ours = [
        {"bet_type": "player", "selection": "Jake Laravia", "market": "reb", "side": side, "line": 5.5,
         "odds": odds, "bookmaker": "Casa", "probability": 0.6}
        for side, odds in (("Under", 1.8), ("Over", 2.0))
    ]  # fmt: skip
    today = date(2026, 12, 27)
    report = external_picks.lazyedge_board(db, today, today, ours)
    [card] = report["cards"]
    assert card["matchup"] == "NOP @ LAL"  # sigla do nosso banco
    assert card["top_pick"] and card["house"] == {"odds": 1.8, "bookmaker": "Casa", "probability": 0.6}
    assert [g["value"] for g in card["profile"]["recent"]] == [7.0, 4.0]  # só jogos antes do dia pedido
    assert card["best"] == {"balance": 1, "hit": 1, "edge": 1} and 0.625 < card["real_chance"] < 0.69
    old, new = report["best"][0]["rows"]
    assert (old["settled"], old["wins"], new["settled"]) == (2, 2, 0)  # dias antes e depois de montar a lista
    past = external_picks.lazyedge_board(db, today, date(2026, 12, 26), [])["cards"]
    assert [(p["selection"], p["status"], p["top_pick"], p["house"]) for p in past] == [
        ("Jake LaRavia", "ganha", True, None), ("Austin Reaves", "ganha", True, None),
    ]  # fmt: skip
    record, groups = report["indicated"], {r["label"]: r for r in report["tables"][0]["rows"]}
    assert (record["settled"], record["wins"], record["days"]) == (2, 2, 1)  # o dia de hoje não conta
    assert record["profit"] == pytest.approx(0.6667 + 1.2222) and len(record["ci95"]) == 2
    assert record["said"] == pytest.approx((0.75 + 0.6) / 2)
    assert [groups[g]["settled"] for g in tracker.GROUPS] == [1, 0, 0, 1]
    assert groups["Esperado"]["roi_after_fee"] == pytest.approx(0.6667 - 0.05 * 0.4, abs=1e-4)


def test_lazyedge_nao_indica_under_com_a_projecao_acima_da_linha():
    pick = external_picks._lazyedge_pick("2026-12-28", "NO @ TOR", FREE, "Under", 0.6, 0.7)
    assert external_picks._lazyedge_top([pick | {"projection": 5.0}])
    assert not external_picks._lazyedge_top([pick | {"projection": 6.0}])
    assert not external_picks._lazyedge_top([pick | {"stat": "fg3m"}])  # o registro não mede cestas de 3


def test_regra_de_aposta_guarda_o_palpite_como_estava_quando_cumpriu(tmp_path, monkeypatch):
    db, day = tmp_path / "nba.db", "2026-12-28"
    history = pd.DataFrame(
        {"player_name": ["Jake LaRavia"], "game_date": pd.to_datetime([day]), "reb": [4.0], "team": ["LAL"],
         "season": ["2026-27"], "opponent": ["NOP"], "minutes": [30.0]}
    )  # fmt: skip
    context = {"history": history, "team_table": history}
    monkeypatch.setattr(external_picks.service, "load_context", lambda _db: context)

    def pick(player: str, chance: float, stat: str = "reb", **extra) -> dict:
        row = FREE | {"player": player, "stat": stat}
        return external_picks._lazyedge_pick(day, "NOP @ LAL", row, "Under", 0.6, chance, **extra)

    def store(picks: list[dict], odds: dict[str, float], line: float = 5.5) -> None:
        external_picks.set_state(
            db, "external:picks:lazyedge", {day: {external_picks._pick_key(p): p for p in picks}}
        )
        quotes = [
            {"selection_key": f"{key}|Under", "line": line, "odds": price, "bookmaker": book,
             "updated_at": day}
            for key, best in odds.items()
            for book, price in (("Pior", best - 0.05), ("Melhor", best))
        ]  # fmt: skip
        external_picks.set_state(db, f"odds_board:{day}", quotes)

    picks = [
        pick("Jake LaRavia", 0.65, projection=4.1), pick("Jake LaRavia", 0.8, "pts"),  # só rebote tem odd
        pick("Chance Baixa", 0.649), pick("Odd Baixa", 0.9), pick("Projeção Contra", 0.7, projection=6.0),
        pick("Cesta Três", 0.7, "3pm"), pick("Do Arquivo", 0.7, seal=9),
    ]  # fmt: skip
    odds = {
        "jakelaravia|reb": 1.53, "chancebaixa|reb": 1.9, "oddbaixa|reb": 1.52, "projecaocontra|reb": 1.9,
        "cestatres|fg3m": 1.9, "doarquivo|reb": 1.9,
    }  # fmt: skip
    store(picks, odds, line=6.5)
    assert external_picks.lazyedge_rule(db, day) == {}  # outra linha não serve
    store(picks, odds)
    [(name, kept)] = external_picks.lazyedge_rule(db, day)[day].items()
    assert (name, kept["odds"], kept["bookmaker"], kept["status"]) == (
        "jakelaravia", 1.53, "Melhor", "pendente",
    )  # fmt: skip
    # No dia seguinte o arquivo público troca o número: o guardado não muda e fecha na odd da casa.
    store([pick("Jake LaRavia", 0.55, seal=9)], {"jakelaravia|reb": 2.5})
    kept = external_picks.lazyedge_rule(db, "2026-12-29")[day]["jakelaravia"]
    assert (kept["probability"], kept["odds"], kept["status"], kept["value"]) == (0.65, 1.53, "ganha", 4.0)
    record = external_picks._record("Regra", external_picks._listed({"x": kept}))
    assert (record["settled"], record["days"]) == (1, 1) and record["profit"] == pytest.approx(0.53)


def test_melhores_do_dia_cortam_palpite_fraco_e_preco_que_nao_existia():
    def pick(player: str, price: float, chance: float, stat: str = "reb") -> dict:
        row = FREE | {"player": player, "stat": stat}
        return external_picks._lazyedge_pick("2026-12-29", "HOU @ LAL", row, "Under", price, chance)

    names = lambda order, picks: [p["selection"] for p in external_picks._lazyedge_best(picks, order)]  # noqa: E731
    picks = [
        pick("Favorito", 0.70, 0.71), pick("Vantagem", 0.50, 0.65), pick("Chance", 0.62, 0.72),
        pick("Abaixo de 60", 0.40, 0.599), pick("Preço cobra tudo", 0.66, 0.66),
        pick("Três", 0.5, 0.7, "3pm"),
    ]  # fmt: skip
    assert names("balance", picks) == ["Chance", "Favorito", "Vantagem"]
    assert names("hit", picks) == ["Favorito", "Chance", "Vantagem"]
    assert names("edge", picks) == ["Vantagem", "Chance", "Favorito"]
    many = [pick(f"Jogador {n}", 0.5, 0.6 + n / 1000) for n in range(60)]
    assert len(names("balance", many)) == 50 and names("balance", many)[0] == "Jogador 59"
    # Conta refeita à mão: −0,0319 + 0,8991 × logit(0,65) + 0,1869 × logit(0,72).
    assert external_picks._real_chance(0.72, 1 / 0.65) == pytest.approx(0.6684, abs=1e-4)
    assert external_picks._real_chance(1.0, 2.0) < 0.75 and external_picks._real_chance(1.0, 1.0) < 1  # 100%
    ghost = pick("Linha sem negócio", 0.55, 1.0) | {"seal": 1}
    assert [p["selection"] for p in external_picks._listed({"a": ghost, "b": picks[1]})] == ["Vantagem"]
