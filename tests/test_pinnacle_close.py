"""Fechamento da Pinnacle: lado e linha certos, poucos pedidos, só automáticas e apostas reais."""

import json
import sqlite3

import pytest

from src.betting import pinnacle_close, tracker
from src.live_providers import ApiKeys, FeedClient

DAY = "2026-12-27"


def _prop(player: str, stat: str, line: float, fair: float) -> dict:
    return {"player": player, "stat": stat, "closingLine": line, "closingOverFairProb": fair}


def _page(*props: dict, total: int = 1) -> dict:
    return {"totalGames": total, "props": list(props)}


@pytest.fixture
def paths(tmp_path):
    """Banco com um jogo no dia e um palpite por origem, todos já liquidados."""
    db, bets = tmp_path / "nba.db", tmp_path / "bets.sqlite"
    with sqlite3.connect(db) as connection:
        connection.execute("CREATE TABLE games (game_id TEXT, game_date TEXT)")
        connection.execute("INSERT INTO games VALUES ('1', ?)", (DAY,))
    base = dict(game_date=DAY, game_key=f"{DAY}:AAA:BBB", matchup="BBB @ AAA", kind="simulado", stake=1)
    base |= dict(bet_type="player", selection="José Silva", market="pts", odds=1.5, probability=0.6)
    for side, line in (("Under", 20.5), ("Under", 24.5), ("Over", 20.5), ("Under", 20.5)):
        tracker.add_bet(bets, base | dict(side=side, line=line))
    with tracker.connect(bets) as connection:
        connection.execute("UPDATE bets SET status='ganha', profit=0.5")
        connection.execute("UPDATE bets SET origin='auto' WHERE id IN (1,2)")
        connection.execute("UPDATE bets SET origin='auto_todas' WHERE id=3")  # o 4 é simulado do usuário
    return db, bets


@pytest.fixture
def asked(monkeypatch):
    """Respostas da fonte por página, no lugar da rede; devolve a lista de pedidos feitos."""
    calls: list[dict] = []
    pages: dict[int, dict] = {0: _page(_prop("Jose Silva", "Points", 20.5, 0.45))}

    def get(self, provider, url, *, params, headers):
        calls.append(params)
        assert headers["X-RapidAPI-Key"] == "CHAVE-PRIVADA"
        return pages[params["offset"]]

    monkeypatch.setattr(FeedClient, "get", get)
    return calls, pages


KEYS = ApiKeys(pinnacle_props="CHAVE-PRIVADA")


def test_grava_a_chance_do_lado_e_da_linha_nas_automaticas(paths, asked):
    db, bets = paths
    assert pinnacle_close.fill(db, bets, DAY, KEYS) == 0 and not asked[0]  # dia ainda não encerrado
    assert pinnacle_close.fill(db, bets, "2026-12-28", KEYS) == 3
    fair = tracker.list_bets(bets).sort_values("id")["pinnacle_fair"].tolist()
    assert fair[0] == pytest.approx(0.55) and fair[2] == pytest.approx(0.45)
    assert 0.65 < fair[1] < 0.75  # 4 pontos acima da linha: o Under fica mais provável
    assert fair[3] != fair[3]  # simulado do usuário não é tocado (NaN)
    assert pinnacle_close.fill(db, bets, "2026-12-28", KEYS) == 0 and len(asked[0]) == 1

    metrics = tracker.metrics(tracker.list_bets(bets), tracker.AUTO_KIND)["pinnacle"]
    assert metrics["bets"] == 2 and metrics["games"] == 1
    assert metrics["average"] == pytest.approx((1.5 * fair[0] + 1.5 * fair[1]) / 2 - 1)
    assert tracker.metrics(tracker.list_bets(bets), "simulado")["pinnacle"] is None


def test_aposta_real_entra_mesmo_antiga(paths, asked):
    db, bets = paths
    with tracker.connect(bets) as connection:
        connection.execute("UPDATE bets SET kind='apostado' WHERE id=4")
    assert pinnacle_close.fill(db, bets, "2027-01-20", KEYS) == 1  # as automáticas já passaram do limite
    metrics = tracker.metrics(tracker.list_bets(bets), "apostado")["pinnacle"]
    assert metrics["bets"] == 1 and metrics["average"] == pytest.approx(1.5 * 0.55 - 1)


def test_nome_sem_sufixo_na_pinnacle_acha_o_jogador(paths, asked):
    db, bets = paths
    asked[1][0] = _page(_prop("Darius Acuff", "Points", 20.5, 0.45))
    with tracker.connect(bets) as connection:
        connection.execute("UPDATE bets SET selection='Darius Acuff Jr.' WHERE id=1")
    assert pinnacle_close.fill(db, bets, "2026-12-28", KEYS) == 1


def test_dia_guardado_nao_e_pedido_de_novo_nem_precisa_de_chave(paths, asked):
    db, bets = paths
    calls, pages = asked
    pages[0] = _page(total=11)
    pages[10] = _page(_prop("José Silva", "Points", 20.5, 0.45), total=11)
    assert pinnacle_close.fill(db, bets, "2026-12-28") == 0 and not calls  # sem chave e sem arquivo
    assert pinnacle_close.fill(db, bets, "2026-12-28", KEYS) == 3
    assert [c["offset"] for c in calls] == [0, 10]
    with tracker.connect(bets) as connection:
        connection.execute("UPDATE bets SET pinnacle_fair=NULL")
    assert pinnacle_close.fill(db, bets, "2026-12-28") == 3 and len(calls) == 2


def test_dia_sem_todos_os_resultados_nao_e_guardado(paths, asked):
    db, bets = paths
    calls, pages = asked
    with sqlite3.connect(db) as connection:
        connection.execute("INSERT INTO games VALUES ('2', ?)", (DAY,))
    folder = db.with_name("analyses") / "pinnacle_props"
    assert pinnacle_close.fill(db, bets, "2026-12-28", KEYS) == 0 and not folder.exists()
    pages[0] = _page(total=0)
    assert pinnacle_close.fill(db, bets, "2026-12-30", KEYS) == 0 and not folder.exists()
    pages[0] = _page(_prop("José Silva", "Points", 20.5, 0.45))  # 3 dias depois vale o que houver
    assert pinnacle_close.fill(db, bets, "2026-12-30", KEYS) == 3
    assert json.loads((folder / f"{DAY}_0.json").read_text(encoding="utf-8"))["totalGames"] == 1


def test_limite_diario_e_falha_da_fonte_nao_derrubam_a_liquidacao(paths, monkeypatch, caplog):
    db, bets = paths
    calls = []

    class Reply:
        ok, status_code, content = False, 403, b""

    monkeypatch.setattr("src.live_providers.requests.get", lambda *a, **k: calls.append(1) or Reply())
    for _ in range(4):
        assert pinnacle_close.fill(db, bets, "2026-12-28", KEYS) == 0
    assert len(calls) == 2  # no máximo 2 pedidos por dia
    assert "HTTP 403" in caplog.text and "CHAVE-PRIVADA" not in caplog.text


@pytest.mark.parametrize("market,line", [("pts", 0.5), ("pts", 35.5), ("reb", 4.5), ("ast", 11.5)])
def test_chance_em_outras_linhas_cai_conforme_a_linha_sobe(market, line):
    chances = [pinnacle_close.fair_over(market, line, 0.5, line + gap) for gap in (0, 1, 2, 5)]
    assert chances[0] == 0.5 and chances == sorted(chances, reverse=True) and chances[-1] > 0
