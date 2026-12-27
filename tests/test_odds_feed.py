"""SportsGameOdds: conversão da resposta e gasto do limite mensal (sem rede; formato da API v2)."""

from __future__ import annotations

import pytest

from src.betting.odds_feed import SGO_STATS, fetch_sgo_props
from src.live_providers import SGO_MONTHLY_GAMES, ApiKeys, FeedClient, ProviderError

GAMES = [
    {"game_key": "2026-12-27:CHI:CLE", "tipoff": "2026-12-28T01:00Z"},
    {"game_key": "2026-12-27:WAS:BOS", "tipoff": "2026-12-27T23:00Z"},
]


def _offer(odds, line, available=True):
    return {"odds": odds, "overUnder": line, "available": available}


def _event(home, away, starts_at, odds):
    return {
        "status": {"startsAt": starts_at},
        "teams": {"home": {"names": {"long": home}}, "away": {"names": {"long": away}}},
        "players": {"COBY_1": {"name": "Coby White"}, "SARR_1": {"name": "Alexandre Sarr"}},
        "odds": {key: {"byBookmaker": books} for key, books in odds.items()},
    }


def _client(tmp_path, monkeypatch, payload):
    asked = []

    class Reply:
        ok, status_code, content = True, 200, b""

        def json(self):
            return payload

    def get(url, **kwargs):
        asked.append({"url": url, **kwargs})
        return Reply()

    monkeypatch.setattr("src.live_providers.requests.get", get)
    return FeedClient(tmp_path / "nba.db", ApiKeys(sportsgameodds="CHAVE-PRIVADA")), asked


def test_sgo_converte_linhas_e_ignora_o_que_nao_esta_a_venda(tmp_path, monkeypatch):
    first = _event(
        "Chicago Bulls",
        "Cleveland Cavaliers",
        "2026-12-28T01:00:00.000Z",
        {
            "threePointersMade-COBY_1-game-ou-over": {
                "draftkings": _offer("-110", "2.5"),
                "fanduel": _offer("+120", "2.5", available=False),
                "unknown": _offer("+150", "2.5"),
                "betmgm": _offer("", "2.5"),
            },
            "threePointersMade-COBY_1-game-ou-under": {"draftkings": _offer("+105", "2.5")},
            "points-COBY_1-game-ou-over": {"draftkings": _offer("-110", "20.5")},  # já vem da The Odds API
        },
    )
    second = _event(
        "Washington Wizards",
        "Boston Celtics",
        "2026-12-27T23:00:00.000Z",
        {"blocks-SARR_1-game-ou-over": {"espnbet": _offer("+190", "1.5")}},
    )
    other_day = _event(
        "Chicago Bulls",
        "Boston Celtics",
        "2026-12-29T01:00:00.000Z",
        {"steals-COBY_1-game-ou-over": {"draftkings": _offer("-110", "0.5")}},
    )
    client, asked = _client(tmp_path, monkeypatch, {"data": [first, second, other_day]})
    quotes = fetch_sgo_props(client, GAMES)
    fields = ("game_key", "name_key", "market", "side", "line", "odds", "bookmaker")
    assert [tuple(q[f] for f in fields) for q in quotes] == [
        ("2026-12-27:CHI:CLE", "cobywhite", "fg3m", "Over", 2.5, 1.91, "DraftKings"),
        ("2026-12-27:CHI:CLE", "cobywhite", "fg3m", "Under", 2.5, 2.05, "DraftKings"),
        ("2026-12-27:WAS:BOS", "alexsarr", "blk", "Over", 1.5, 2.9, "ESPN Bet"),  # nome do nosso banco
    ]
    params = asked[0]["params"]
    assert (params["limit"], params["startsBefore"]) == ("2", "2026-12-28T02:00:00Z")
    assert params["oddIDs"].count("PLAYER_ID") == len(SGO_STATS)
    assert "CHAVE-PRIVADA" not in str(params) and asked[0]["headers"]["X-Api-Key"] == "CHAVE-PRIVADA"
    assert "CHAVE-PRIVADA" not in repr(client.keys)


def test_sgo_para_no_limite_mensal_local(tmp_path, monkeypatch):
    client, asked = _client(tmp_path, monkeypatch, {"data": []})
    monkeypatch.setattr("src.live_providers.cache_get", lambda *_: None)
    slate = [{"game_key": str(i), "tipoff": "2026-12-28T01:00Z"} for i in range(SGO_MONTHLY_GAMES // 2)]
    fetch_sgo_props(client, slate)
    fetch_sgo_props(client, slate)
    with pytest.raises(ProviderError, match="limite local"):
        fetch_sgo_props(client, GAMES)
    assert len(asked) == 2  # a terceira nem saiu


@pytest.mark.parametrize("payload", [{}, {"data": [{"teams": None}]}, []])
def test_sgo_com_formato_inesperado_vira_aviso(tmp_path, monkeypatch, payload):
    client, _ = _client(tmp_path, monkeypatch, payload)
    with pytest.raises(ProviderError, match="formato inesperado"):
        fetch_sgo_props(client, GAMES)
