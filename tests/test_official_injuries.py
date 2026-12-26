from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import requests

from src import official_injuries as oi
from src.ml import inference
from src.ml.features import REPORT_FEATURES, SHADOW_FEATURES, build_features, report_cutoff
from tests.test_ml import _boxes
from tests.test_ml_inference import _approved, _game, _nba_history, small_policy  # noqa: F401

PDF = Path(__file__).parent / "fixtures" / "injury_report_2026-12-13_05_00PM.pdf"
VERSION = datetime(2026, 12, 13, 17, 0)


def test_url_da_versao_usa_relogio_de_12_horas():
    assert oi.report_url(VERSION).endswith("Injury-Report_2026-12-13_05_00PM.pdf")
    assert oi.report_url(datetime(2026, 12, 13, 0, 30)).endswith("_12_30AM.pdf")
    assert oi.report_url(datetime(2026, 12, 13, 12, 0)).endswith("_12_00PM.pdf")


def test_leitura_do_pdf_oficial():
    frame = oi.parse_pdf(PDF.read_bytes(), VERSION)
    players = frame.loc[frame["player"].notna()]
    # Conferido a olho no PDF: 76 jogadores e 18 times ainda sem boletim, em 6 páginas.
    assert len(players) == 76 and frame["status"].eq(oi.NOT_SUBMITTED).sum() == 18
    assert frame["report_datetime"].eq(pd.Timestamp(VERSION)).all()
    assert all(
        team in matchup.split("@") for team, matchup in zip(frame["team"], frame["matchup"], strict=True)
    )
    rows = {(r.team, r.player): r.status for r in players.itertuples()}
    assert rows[("BOS", "George,Paul")] == "Out"  # 1ª linha: data, confronto e time na mesma linha
    assert rows[("BKN", "MurphyIII,Trey")] == "Available"  # time herdado; sem espaços no PDF
    assert rows[("BKN", "Wagner,Moritz")] == "Out"  # motivo em duas linhas
    assert rows[("OKC", "Holmgren,Chet")] == "Out"  # página 2, sem cabeçalho
    assert set(frame["game_date"].dt.date) == {date(2026, 12, 13), date(2026, 12, 14)}


class _Reply:
    def __init__(self, status: int, content: bytes = b""):
        self.status_code, self.content = status, content


def test_busca_volta_ate_a_versao_publicada_e_nao_baixa_de_novo(tmp_path, monkeypatch):
    db = tmp_path / "nba.db"
    calls = []

    def fake_get(url, timeout):
        calls.append(url)
        return _Reply(200, PDF.read_bytes()) if url.endswith("_05_00PM.pdf") else _Reply(404)

    monkeypatch.setattr(oi.requests, "get", fake_get)
    now = datetime(2026, 12, 13, 22, 40, tzinfo=UTC)  # 17:40 ET: 17:30 não existe, 17:00 sim
    assert oi.fetch_latest(db, now) == "2026-12-13T17:00:00"
    assert [u[-12:] for u in calls] == ["_05_30PM.pdf", "_05_00PM.pdf"]
    stored = oi.load_reports(db)
    assert len(stored) == 94 and stored["report_datetime"].eq(pd.Timestamp(VERSION)).all()
    calls.clear()
    assert oi.fetch_latest(db, now) == "2026-12-13T17:00:00"
    assert len(calls) == 1 and len(oi.load_reports(db)) == 94  # só tentou a 17:30; a 17:00 já estava


def test_falha_de_rede_ou_pdf_ruim_nao_derruba(tmp_path, monkeypatch):
    db = tmp_path / "nba.db"
    now = datetime(2026, 12, 13, 22, 40, tzinfo=UTC)

    def offline(url, timeout):
        raise requests.ConnectionError("fora do ar")

    monkeypatch.setattr(oi.requests, "get", offline)
    assert oi.fetch_latest(db, now) is None
    monkeypatch.setattr(oi.requests, "get", lambda url, timeout: _Reply(200, b"%PDF-1.4 lixo"))
    assert oi.fetch_latest(db, now) is None
    assert oi.load_reports(db).empty


# --- variáveis ---
NAMES = {1: "Trey Murphy III", 2: "Ana Lima", 3: "Caio Reis", 4: "Davi Melo", 5: "Eva Cruz", 6: "Igor Paz"}


def _named_boxes() -> pd.DataFrame:
    """Times reais (o confronto do boletim usa siglas da NBA) e nomes "Nome Sobrenome"."""
    boxes = _boxes(games=40)
    boxes[["team", "opponent"]] = boxes[["team", "opponent"]].replace({"AAA": "BOS", "BBB": "NYK"})
    boxes["player_name"] = boxes["player_id"].map(NAMES)
    return boxes


def _day(boxes: pd.DataFrame, g: int) -> pd.Timestamp:
    return boxes.loc[boxes["game_id"].eq(1000 + g), "game_date"].iloc[0]


def _rows(day: pd.Timestamp, hour: float, entries: list[tuple[str, str | None, str]]) -> pd.DataFrame:
    version = day + pd.Timedelta(hours=hour)
    return pd.DataFrame(
        [(version, day, "BOS@NYK", team, player, status) for team, player, status in entries],
        columns=oi.COLUMNS,
    )


def _m10(boxes: pd.DataFrame, pid: int, day: pd.Timestamp) -> float:
    played = boxes.loc[boxes["player_id"].eq(pid) & boxes["played"] & boxes["game_date"].lt(day)]
    return float(played.sort_values("game_date")["minutes"].tail(10).mean())


def _features(boxes: pd.DataFrame, report: pd.DataFrame | None) -> pd.DataFrame:
    frame, features = build_features(boxes, report)
    assert set(REPORT_FEATURES) <= set(features)
    return frame.set_index(["game_id", "player_id"])[list(REPORT_FEATURES)]


def test_desfalque_novo_antigo_status_proprio_e_nome_do_boletim():
    boxes = _named_boxes()
    d10, d11, d14 = _day(boxes, 10), _day(boxes, 11), _day(boxes, 14)
    report = pd.concat(
        [
            # Jogo 10: Ana (jogou o 9) fora = desfalque novo; Caio questionável; nome desconhecido ignorado.
            _rows(
                d10,
                12,
                [
                    ("BOS", "Lima, Ana", "Out"),
                    ("BOS", "Reis, Caio", "Questionable"),
                    ("BOS", "Silva, Zé", "Out"),
                ],
            ),  # fmt: skip
            # Jogo 11: Ana segue fora, mas não jogou o 10 = só no total do boletim.
            _rows(d11, 12, [("BOS", "Lima, Ana", "Out")]),
            # Jogo 14: nome como sai do PDF, sem espaços.
            _rows(d14, 12, [("BOS", "MurphyIII,Trey", "Probable")]),
        ]
    )
    f = _features(boxes, report)
    ana10 = _m10(boxes, 2, d10)
    assert f.loc[(1010, 1), "team_new_out_minutes"] == pytest.approx(ana10)
    assert f.loc[(1010, 1), "team_out_minutes_report"] == pytest.approx(ana10)
    assert f.loc[(1010, 3), "own_questionable"] == 1 and f.loc[(1010, 1), "own_questionable"] == 0
    assert f.loc[(1010, 4)].tolist() == [0.0, 0.0, 0.0, 0.0]  # NYK no confronto, sem ninguém listado
    assert f.loc[(1011, 1), "team_new_out_minutes"] == 0
    assert f.loc[(1011, 1), "team_out_minutes_report"] == pytest.approx(_m10(boxes, 2, d11))
    assert f.loc[(1014, 1), "own_probable"] == 1
    assert f.loc[(1012, 1)].isna().all()  # sem versão: desconhecido, não zero


def test_versao_no_corte_ou_depois_nao_entra():
    boxes = _named_boxes()
    d10 = _day(boxes, 10)
    early = _rows(d10, 12, [("BOS", "Lima, Ana", "Out")])
    base = _features(boxes, early)
    late = pd.concat(
        [
            early,
            _rows(d10, 17, [("BOS", "Reis, Caio", "Out")]),  # exatamente no corte (17:00 ET)
            _rows(d10, 18.5, [("BOS", "Murphy III, Trey", "Doubtful")]),
        ]
    )
    pd.testing.assert_frame_equal(base, _features(boxes, late))
    only_late = _features(boxes, late.loc[late["report_datetime"].ge(d10 + pd.Timedelta(hours=17))])
    assert only_late.loc[(1010, 1)].isna().all()


def test_corte_uma_hora_antes_do_jogo_e_nao_enviado():
    day = pd.Series([pd.Timestamp("2026-12-13")] * 3)
    tipoff = pd.Series([pd.Timestamp("2026-12-13 19:00"), pd.Timestamp("2026-12-13 13:00"), pd.NaT])
    assert report_cutoff(day, tipoff).dt.hour.tolist() == [17, 12, 17]
    boxes = _named_boxes()
    boxes["tipoff"] = boxes["game_date"] + pd.Timedelta(hours=13)  # jogo à tarde: corte às 12:00
    d10 = _day(boxes, 10)
    f = _features(boxes, _rows(d10, 12, [("BOS", "Lima, Ana", "Out")]))
    assert f.loc[(1010, 1)].isna().all()
    pending = _rows(d10, 11, [("BOS", None, oi.NOT_SUBMITTED)])
    f = _features(boxes, pending)
    assert f.loc[(1010, 1)].isna().all() and f.loc[(1010, 4), "team_out_minutes_report"] == 0


def test_boletim_nao_traz_o_futuro_nem_o_proprio_resultado():
    boxes = _named_boxes()
    d10 = _day(boxes, 10)
    report = _rows(d10, 12, [("BOS", "Lima, Ana", "Out"), ("BOS", "Reis, Caio", "Questionable")])
    columns = [*REPORT_FEATURES, *SHADOW_FEATURES]

    def on_the_day(data):
        frame, _ = build_features(data, report)
        return frame.loc[frame["game_date"].eq(d10)].set_index(["game_id", "player_id"])[columns]

    base = on_the_day(boxes)
    assert base["new_absent_pts"].gt(0).any()  # a Ana, fora, vinha pontuando
    changed = boxes.copy()
    later = changed["game_date"].ge(d10) & changed["played"]
    changed.loc[later, ["pts", "reb", "ast", "fga", "fta", "tov", "minutes"]] = 99.0
    pd.testing.assert_frame_equal(base, on_the_day(changed))


def test_sem_boletim_variaveis_vazias():
    f = _features(_named_boxes(), None)
    assert f.isna().all().all()


def test_projecao_usa_o_boletim_do_dia_e_modelo_antigo_segue(tmp_path, small_policy, monkeypatch):  # noqa: F811
    from src.ml import registry
    from tests.test_ml import _gate_rows, _payload

    boxes = _named_boxes()
    day = (boxes["game_date"].max() + pd.Timedelta(days=2)).date()
    history = _nba_history(boxes)
    game = _game(day.isoformat())
    game.home, game.away = "BOS", "NYK"
    today = _rows(pd.Timestamp(day), 9, [("BOS", "Lima, Ana", "Out")]).assign(matchup="NYK@BOS")
    report = pd.concat([_rows(_day(boxes, 10), 12, [("BOS", "Lima, Ana", "Out")]), today])
    old = inference.project_day(boxes, history, [game], day, _approved(tmp_path), ["pts"], None, report)
    assert old["players"] and old["markets"]["pts"]["features"] == ["pts_mean10"]
    path = tmp_path / "novo.sqlite"
    gate, rows = _gate_rows(gain=0.10)
    registry.register_experiment(path, _payload(gate | {"features": ["pts_mean10", *REPORT_FEATURES]}), rows)
    seen = []
    real = inference._fit_policy

    def spy(rows, future, columns, *args, **kwargs):
        seen.append(future[columns])
        return real(rows, future, columns, *args, **kwargs)

    monkeypatch.setattr(inference, "_fit_policy", spy)
    new = inference.project_day(boxes, history, [game], day, path, ["pts"], None, report)
    assert new["players"] and new["markets"]["pts"]["features"][-4:] == list(REPORT_FEATURES)
    future = seen[0]
    assert np.isfinite(future["team_new_out_minutes"]).all() and future["team_new_out_minutes"].gt(0).any()


def test_rotina_do_dia_segue_sem_boletim(tmp_path, monkeypatch):
    captured = []
    game = _game("2026-12-02")
    monkeypatch.setenv("NBA_ML_DIR", str(tmp_path / "ml"))
    monkeypatch.setattr(inference, "production_model", lambda *_: {"id": "x"})
    monkeypatch.setattr("src.live_store.read_live_games", lambda *_: [game])
    monkeypatch.setattr("src.ml.dataset.download_player_boxes", lambda *a, **k: {})
    monkeypatch.setattr("src.ml.dataset.load_player_boxes", lambda *_: pd.DataFrame())
    monkeypatch.setattr("src.ml.dataset.load_injury_reports", lambda *_: pd.DataFrame(columns=oi.COLUMNS))
    monkeypatch.setattr("src.betting.service.load_context", lambda *_: {"history": pd.DataFrame()})
    monkeypatch.setattr(inference.tracking, "load_predictions", lambda *_: None)
    monkeypatch.setattr(inference, "project_day", lambda *a: captured.append(a[-1]) or {"players": {}})

    def broken(*_):
        raise RuntimeError("boletim fora do ar")

    monkeypatch.setattr("src.official_injuries.fetch_latest", broken)
    inference.run_projections(tmp_path / "nba.db", date(2026, 12, 2))
    assert captured[-1] is None
    stored = _rows(pd.Timestamp("2026-12-02"), 9, [("BOS", "Lima, Ana", "Out")])
    monkeypatch.setattr("src.official_injuries.fetch_latest", lambda db: oi.store_report(db, stored))
    inference.run_projections(tmp_path / "nba.db", date(2026, 12, 2))
    assert len(captured[-1]) == 1 and captured[-1]["player"].iloc[0] == "Lima, Ana"
