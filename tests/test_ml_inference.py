import threading

import numpy as np
import pandas as pd
import pytest

from src.betting import service
from src.live_types import LiveGame
from src.ml import inference, registry
from src.ml.models import LEARNERS
from tests.test_ml import _boxes, _gate_rows, _payload


def _game(day: str) -> LiveGame:
    return LiveGame("x", "test", day, "2025-26", "AAA", "BBB", "pre", "2026-01-01T00:00:00")


def _nba_history(boxes: pd.DataFrame) -> pd.DataFrame:
    """O board usa ids da NBA: mesmos jogadores com outros ids e nomes com caixa e pontuação diferentes."""
    played = boxes.loc[boxes["played"]].copy()
    played["player_id"] = played["player_id"] + 1000
    played["player_name"] = played["player_name"].str.lower() + "."  # "J1" → "j1."
    return played[["player_id", "player_name", "team", "game_date", "season"]]


def test_ligacao_por_nome_e_time_e_nome_unico():
    espn = pd.DataFrame(
        {
            "player_id": [1, 2, 3],
            "player_name": ["Luka Dončić", "Jalen Williams", "Ana"],
            "team": ["LAL", "OKC", "AAA"],
        }
    )
    nba = pd.DataFrame(
        {
            "player_id": [10, 20, 21, 30],
            "player_name": ["Luka Doncic", "Jalen Williams", "Jalen Williams", "Ana"],
            "team": ["LAL", "OKC", "DEN", "BBB"],
            "game_date": pd.Timestamp("2026-11-01"),
        }
    )
    links = inference.link_players(espn, nba, pd.Timestamp("2026-12-01").date())
    assert links == {1: 10, 2: 20, 3: 30}  # nome+time; "Ana" trocou de time mas o nome é único


def test_nome_ambiguo_sem_time_nao_liga():
    espn = pd.DataFrame({"player_id": [2], "player_name": ["Jalen Williams"], "team": ["MEM"]})
    nba = pd.DataFrame(
        {
            "player_id": [20, 21],
            "player_name": ["Jalen Williams", "Jalen Williams"],
            "team": ["OKC", "DEN"],
            "game_date": pd.Timestamp("2026-11-01"),
        }
    )
    assert inference.link_players(espn, nba, pd.Timestamp("2026-12-01").date()) == {}


def test_lookup_so_linhas_de_meio_ponto():
    state = {"players": {"7|pts": {"mean": 10.0, "low": 6, "high": 14, "over": [0.99, 0.9, 0.6]}}}
    assert inference.lookup(state, 7, "pts", 1.5)["over"] == 0.9
    assert inference.lookup(state, 7, "pts", 2.0) is None  # linha inteira: método atual
    assert inference.lookup(state, 7, "pts", 9.5) is None  # fora da grade
    assert inference.lookup(state, 8, "pts", 1.5) is None
    traded = {"players": {"7|pts": state["players"]["7|pts"] | {"team": "BOS"}}}
    assert inference.lookup(traded, 7, "pts", 1.5, "BOS")["over"] == 0.9
    assert inference.lookup(traded, 7, "pts", 1.5, "NYK") is None  # trocado: projeção do time antigo


@pytest.fixture
def small_policy(monkeypatch):
    monkeypatch.setattr(inference, "VALIDATION_ROWS", 60)
    only_ridge = {"ridge": LEARNERS["ridge"]}
    monkeypatch.setattr(inference, "LEARNERS", only_ridge)
    monkeypatch.setattr("src.ml.models.LEARNERS", only_ridge)


def _approved(tmp_path):
    path = tmp_path / "registry.sqlite"
    report, rows = _gate_rows(gain=0.10)
    registry.register_experiment(path, _payload(report), rows)
    assert registry.production_model(path, "pts")
    return path


def test_projecao_do_dia_com_ids_da_nba(tmp_path, small_policy):
    boxes = _boxes(games=60, seed=2)
    day = (boxes["game_date"].max() + pd.Timedelta(days=2)).date()
    report = inference.project_day(
        boxes, _nba_history(boxes), [_game(day.isoformat())], day, _approved(tmp_path), ["pts", "reb"]
    )
    assert set(report["markets"]) == {"pts"}  # reb não tem modelo aprovado
    assert report["markets"]["pts"]["selected"] == "ridge"
    assert report["players"] and all(k.endswith("|pts") for k in report["players"])
    assert {int(k.split("|")[0]) for k in report["players"]} <= set(range(1001, 1007))
    game = _game(day.isoformat())
    assert {item["team"] for item in report["players"].values()} <= {game.home, game.away}
    for item in report["players"].values():
        over = np.array(item["over"])
        assert np.isfinite(item["mean"]) and item["low"] <= item["mean"] <= item["high"] + 1
        assert np.all(np.diff(over) <= 1e-9) and 0 < over.min() and over.max() < 1


def test_jogo_sem_boletim_usa_ajuste_sem_as_variaveis_do_boletim(tmp_path, small_policy, monkeypatch):
    boxes = _boxes(games=60, seed=2)
    day = (boxes["game_date"].max() + pd.Timedelta(days=2)).date()
    args = (_nba_history(boxes), [_game(day.isoformat())], day, _approved(tmp_path), ["pts"])
    real_build, fitted = inference.build_features, []

    def build(frame, report):  # boletim de todos os jogos passados; no de hoje, só o AAA já mandou o seu
        out, features = real_build(frame, report)
        for name in inference.REPORT_FEATURES:
            out[name] = np.random.default_rng(5).uniform(0, 40, len(out))
            out.loc[out["game_id"].lt(0) & out["team"].eq("BBB"), name] = np.nan
        return out, features

    def fit(rows, future, columns, stat, learners=None):
        fitted.append((set(future["team"]), bool(set(inference.REPORT_FEATURES) & set(columns)), learners))
        return real_fit(rows, future, columns, stat, learners)

    real_fit = inference._fit_policy
    monkeypatch.setattr(inference, "build_features", build)
    monkeypatch.setattr(inference, "_fit_policy", fit)
    monkeypatch.setattr(
        inference,
        "production_model",
        lambda path, market: (
            (model := registry.production_model(path, market))
            | {"features": [*dict.fromkeys([*model["features"], *inference.REPORT_FEATURES])]}
        ),
    )
    report = inference.project_day(boxes, *args)
    assert fitted == [({"AAA", "BBB"}, True, None), ({"BBB"}, False, ["ridge"])]
    assert {i["team"]: i["injury_report"] for i in report["players"].values()} == {"AAA": True, "BBB": False}
    blind = sum(i["team"] == "BBB" for i in report["players"].values())
    assert report["markets"]["pts"]["without_injury_report"] == blind > 0


def test_sombra_e_gravada_sem_mudar_a_chance_servida(tmp_path, small_policy, monkeypatch):
    boxes = _boxes(games=60, seed=2)
    day = (boxes["game_date"].max() + pd.Timedelta(days=2)).date()
    args = (_nba_history(boxes), [_game(day.isoformat())], day, _approved(tmp_path), ["pts"])
    plain = inference.project_day(boxes, *args)
    assert all("shadow_over" not in item for item in plain["players"].values())  # sem boletim, sem sombra
    real_build = inference.build_features

    def build(frame, report):
        out, features = real_build(frame, report)
        for k, name in enumerate(inference.SHADOW_FEATURES):
            out[name] = np.random.default_rng(k).uniform(0, 40, len(out))
        assert not set(inference.SHADOW_FEATURES) & set(features)  # fora do treino de produção
        return out, features

    monkeypatch.setattr(inference, "build_features", build)
    shadowed = inference.project_day(boxes, *args)
    assert shadowed["players"].keys() == plain["players"].keys()
    for key, item in shadowed["players"].items():
        over = item.pop("shadow_over")
        assert len(over) == len(item["over"]) and np.all(np.diff(over) <= 1e-9) and over != item["over"]
        assert item == plain["players"][key]
    # Agenda com o mesmo time duas vezes no dia: a sombra não pode derrubar as projeções servidas.
    twice = (args[0], [_game(day.isoformat())] * 2, *args[2:])
    assert inference.project_day(boxes, *twice)["players"].keys() == plain["players"].keys()


def test_card_grava_a_sombra_do_lado_apostado():
    ml = {"shadow_over": 0.7, "market_weight": 0.0}
    under = service._shadow(ml, "Under", 0.4, 0.45)
    assert under["shadow_probability"] == pytest.approx(0.3)
    assert under["shadow_hit_probability"] == pytest.approx(0.45)  # peso zero: só o mercado
    assert set(service._shadow(None, "Over", 0.6, 0.5).values()) == {None}
    assert service._shadow(ml, "Over", 0.6, None)["shadow_hit_probability"] is None  # sem o preço sem margem


def test_projecao_nao_usa_jogos_do_proprio_dia(tmp_path, small_policy):
    boxes = _boxes(games=60, seed=2)
    day = boxes["game_date"].max().date()  # o último jogo é "hoje": não pode entrar
    history = _nba_history(boxes.loc[boxes["game_date"].lt(pd.Timestamp(day))])
    path = _approved(tmp_path)
    base = inference.project_day(boxes, history, [_game(day.isoformat())], day, path, ["pts"])
    changed = boxes.copy()
    changed.loc[changed["game_date"].eq(pd.Timestamp(day)) & changed["played"], "pts"] = 99.0
    after = inference.project_day(changed, history, [_game(day.isoformat())], day, path, ["pts"])
    assert base["players"] and base["players"] == after["players"]
    assert base["markets"]["pts"]["fit"] == after["markets"]["pts"]["fit"]  # o jogo de hoje não entra


def test_ajuste_do_dia_tem_impressao_digital_dos_dados(tmp_path, small_policy):
    boxes = _boxes(games=60, seed=2)
    day = (boxes["game_date"].max() + pd.Timedelta(days=2)).date()
    args = (_nba_history(boxes), [_game(day.isoformat())], day, _approved(tmp_path), ["pts"])
    fit = inference.project_day(boxes, *args)["markets"]["pts"]["fit"]
    assert fit == inference.project_day(boxes, *args)["markets"]["pts"]["fit"]  # determinístico
    revised = boxes.copy()
    revised.loc[revised["played"].idxmax(), "pts"] += 1  # fonte revisou um box score antigo
    assert inference.project_day(revised, *args)["markets"]["pts"]["fit"] != fit


def test_espn_atrasada_mantem_o_metodo_atual(tmp_path, small_policy):
    boxes = _boxes(games=60, seed=2)
    day = (boxes["game_date"].max() + pd.Timedelta(days=3)).date()
    history = _nba_history(boxes)
    late = (
        history.loc[history["team"].eq("AAA")]
        .tail(1)
        .assign(game_date=pd.Timestamp(day) - pd.Timedelta(days=1))
    )
    report = inference.project_day(
        boxes, pd.concat([history, late]), [_game(day.isoformat())], day, _approved(tmp_path), ["pts"]
    )
    assert not report["players"]
    assert "AAA" in next(iter(report["skipped_games"].values()))


def test_sem_modelo_aprovado_nada_muda(tmp_path):
    boxes = _boxes()
    day = (boxes["game_date"].max() + pd.Timedelta(days=2)).date()
    report = inference.project_day(
        boxes, _nba_history(boxes), [_game(day.isoformat())], day, tmp_path / "vazio.sqlite", ["pts"]
    )
    assert report["reason"] == "Nenhum modelo aprovado" and not report["players"]


def test_card_do_board_usa_o_modelo_e_mostra_a_confiabilidade():
    state = {
        "players": {"7|pts": {"mean": 21.0, "low": 14, "high": 28, "over": [0.99] * 20 + [0.62] + [0.4] * 9}},
        "markets": {
            "pts": {
                "version": "pts-abc",
                "fit": "f00d",
                "selected": "xgboost",
                "test": {"improvement": 0.031, "test_rows": 52000, "fold_wins": 8, "folds": 9, "ece": 0.012},
            }
        },
    }
    ml = service._ml_projection(state, 7, "pts", 20.5)
    assert ml["over"] == 0.62 and ml["model"]["source"] == "ml"
    assert ml["model"]["version"] == "pts-abc+f00d"  # a memória sabe qual ajuste diário previu
    assert "3.1%" in ml["model"]["reliability"] and "52.000" in ml["model"]["reliability"]
    state["players"]["7|pts"]["injury_report"] = False
    assert service._ml_projection(state, 7, "pts", 20.5)["model"]["version"] == "pts-abc+f00d+sem-boletim"
    assert service._ml_projection(state, 7, "reb", 20.5) is None
    assert service._ml_projection(None, 7, "pts", 20.5) is None


def test_homonimo_na_espn_nao_usa_so_o_nome():
    espn = pd.DataFrame(
        {"player_id": [1, 2], "player_name": ["Ana Lima", "Ana Lima"], "team": ["AAA", "CCC"]}
    )
    nba = pd.DataFrame({"player_id": [10], "player_name": ["Ana Lima"], "team": ["AAA"],
                        "game_date": pd.Timestamp("2026-11-01")})  # fmt: skip
    assert inference.link_players(espn, nba, pd.Timestamp("2026-12-01").date()) == {1: 10}


def test_estado_guarda_so_o_dia_atual(tmp_path, monkeypatch):
    from datetime import date

    from src.live_store import get_state, set_state

    db = tmp_path / "nba.db"
    set_state(db, "ml_projections:2026-12-01", {"players": {}})
    set_state(db, "odds_board:2026-12-01", [])
    monkeypatch.setattr("src.live_store.read_live_games", lambda *_: [])
    monkeypatch.setattr("src.ml.dataset.load_player_boxes", lambda *_: pd.DataFrame())
    monkeypatch.setattr("src.betting.service.load_context", lambda *_: {"history": pd.DataFrame()})
    inference.run_projections(db, date(2026, 12, 2), download=False)
    assert get_state(db, "ml_projections:2026-12-01") is None
    assert get_state(db, "ml_projections:2026-12-02") is not None
    assert get_state(db, "odds_board:2026-12-01") == []  # outras chaves ficam


def test_rollback_restaura_as_variaveis_do_modelo(tmp_path, small_policy, monkeypatch):
    boxes = _boxes(games=60, seed=2)
    day = (boxes["game_date"].max() + pd.Timedelta(days=2)).date()
    path = tmp_path / "registry.sqlite"
    used = []
    real_fit = inference._fit_policy
    monkeypatch.setattr(
        inference, "_fit_policy", lambda r, f, cols, m: used.append(cols) or real_fit(r, f, cols, m)
    )
    for features in (["pts_mean10", "minutes_5"], ["pts_mean3"]):  # 1º modelo, depois um 2º que o substitui
        report, rows = _gate_rows(gain=0.10)
        in_use = rows.assign(p_selected=rows["p_metodo_atual"])  # o que está no ar é pior
        registry.register_experiment(path, _payload(report | {"features": features}), rows, in_use)
    args = (boxes, _nba_history(boxes), [_game(day.isoformat())], day, path, ["pts"])
    inference.project_day(*args)
    registry.rollback(path, "pts")
    report = inference.project_day(*args)
    assert used == [["pts_mean3"], ["pts_mean10", "minutes_5"]]
    assert report["markets"]["pts"]["features"] == ["pts_mean10", "minutes_5"]


def test_variavel_que_sumiu_do_codigo_pula_o_mercado(tmp_path, small_policy):
    boxes = _boxes(games=60, seed=2)
    day = (boxes["game_date"].max() + pd.Timedelta(days=2)).date()
    path = tmp_path / "registry.sqlite"
    report, rows = _gate_rows(gain=0.10)
    registry.register_experiment(path, _payload(report | {"features": ["variavel_antiga"]}), rows)
    result = inference.project_day(boxes, _nba_history(boxes), [_game(day.isoformat())], day, path, ["pts"])
    assert not result["players"] and "variavel_antiga" in result["skipped_markets"]["pts"]


def test_sem_modelo_aprovado_nao_baixa_nada(tmp_path, monkeypatch):
    from datetime import date

    def must_not_download(*_args, **_kwargs):
        raise AssertionError("baixou o histórico sem modelo aprovado")

    monkeypatch.setenv("NBA_ML_DIR", str(tmp_path / "ml"))
    monkeypatch.setattr("src.live_store.read_live_games", lambda *_: [_game("2026-12-02")])
    monkeypatch.setattr("src.ml.dataset.download_player_boxes", must_not_download)
    monkeypatch.setattr("src.ml.dataset.load_player_boxes", lambda *_: pd.DataFrame())
    monkeypatch.setattr("src.betting.service.load_context", lambda *_: {"history": pd.DataFrame()})
    result = inference.run_projections(tmp_path / "nba.db", date(2026, 12, 2))
    assert result["reason"] == "Nenhum modelo aprovado"


def test_board_dispara_as_projecoes_do_dia_uma_vez(tmp_path, monkeypatch):
    from datetime import date

    from src.live_store import set_state

    ran = []
    monkeypatch.setenv("NBA_AUTO_SYNC", "1")
    monkeypatch.setattr(inference, "_started", set())
    monkeypatch.setattr(inference, "run_projections", lambda db, day: ran.append(day) or {})
    db, day = tmp_path / "nba.db", date(2026, 12, 4)
    assert inference.ensure_projections(db, day) is True
    assert inference.ensure_projections(db, day) is False  # já disparado neste processo
    set_state(db, "ml_projections:2026-12-05", {"players": {}})
    assert inference.ensure_projections(db, date(2026, 12, 5)) is False  # o dia já tem projeção
    monkeypatch.setenv("NBA_AUTO_SYNC", "0")
    assert inference.ensure_projections(db, date(2026, 12, 6)) is False  # desligado (testes, nuvem)
    for thread in threading.enumerate():
        if thread.name == "ml-projections":
            thread.join(5)
    assert ran == [day]
