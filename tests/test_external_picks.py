"""Comparativo com ferramentas externas: mesmos dias, guarda dos dias fechados e fonte fora do ar."""

import json
from datetime import date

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
    ]
}
PICK = {
    "playerName": "Austin Reaves", "teamAbbr": "LAL", "opponentAbbr": "MEM", "statType": "Points",
    "line": 28.5, "direction": "Under", "outcome": "pending", "odds": -116,
}  # fmt: skip
PROPS = {
    "2026-12-26": {"n": 293, "won": 165, "avg_price": 0.568},
    "2026-12-25": {"n": 202, "won": 123, "avg_price": 0.577},
    "2026-12-10": {"n": 170, "won": 96, "avg_price": 0.56},
}
PARTIAL = "2026-12-10"  # um jogo ficou sem nota


class Reply:
    def __init__(self, day: str):
        props = PROPS.get(day)
        games = 8 if props else 0
        graded = games - (day == PARTIAL)
        text = json.dumps({"totals": {"games": games, "graded": graded, "props_main": props}})
        self.payload = {"result": {"content": [{"type": "text", "text": text}]}}

    def raise_for_status(self) -> None: ...

    def json(self) -> dict:
        return self.payload


@pytest.fixture
def sources(monkeypatch):
    """Fontes de mentira: devolve os dias pedidos ao LazyEdge."""
    asked: list[str] = []

    def get(_self, _provider, url, **_kwargs):
        return RECORD if url.endswith("track-record") else {"slateDate": "2026-12-27", "picks": [PICK]}

    def post(_url, **kwargs):
        asked.append(kwargs["json"]["params"]["arguments"]["date"])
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
    assert report["today"][1]["picks"][0] | {"matchup": ""} == {
        "selection": "Austin Reaves", "matchup": "", "market": "Pontos", "side": "Under", "line": 28.5,
        "odds": 1.86, "status": "pendente",
    }  # fmt: skip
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
    monkeypatch.setattr(FeedClient, "get", lambda *_args, **_kwargs: {"outro": 1})
    monkeypatch.setattr(external_picks.requests, "post", lambda *_args, **_kwargs: Reply(TODAY.isoformat()))
    report = client.get("/api/external-picks")
    assert report.status_code == 200 and "formato" in report.json()["sources"][1]["error"]
