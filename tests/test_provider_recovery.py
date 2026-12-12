from datetime import UTC, date, datetime, timedelta

import pandas as pd
import pytest

from src.injuries import injury_snapshot, refresh_injuries
from src.live_providers import ProviderError
from src.live_store import set_state
from src.live_types import LiveGame
from src.player_matchups import collect_pending_matchups
from src.season_sync import SeasonSync


@pytest.mark.parametrize("recovered_provider", ["NBA", "ESPN"])
def test_new_monitor_retries_public_provider_after_temporary_network_failure(
    tmp_path, monkeypatch, recovered_provider
):
    path = tmp_path / "nba.db"
    now = datetime(2026, 10, 28, 17, tzinfo=UTC)
    connected = False
    calls = []
    set_state(path, "archive_next", now.timestamp() + 3600)
    monkeypatch.setattr("src.season_sync.utc_now", lambda: now)
    monkeypatch.setattr("src.analysis_archive.run_daily_analysis", lambda _: {})

    def fetch(client, day, provider):
        calls.append(provider)
        if not connected or provider != recovered_provider:
            raise ProviderError("Conexão recusada nesta rede")
        return [
            LiveGame(
                "public-test", provider, day.isoformat(), "2026-27", "BOS", "NYK", "pre", now.isoformat()
            )
        ]

    monkeypatch.setattr("src.season_sync.fetch_public_live", fetch)
    failed = SeasonSync(path).run_once(date(2026, 10, 28))
    assert not failed["live_available"]
    assert calls == ["NBA", "ESPN"]
    calls.clear()
    connected = True
    now += timedelta(seconds=301)
    recovered = SeasonSync(path).run_once(date(2026, 10, 28))
    assert recovered["live_available"]
    assert recovered["live_source"] == recovered_provider
    assert recovered_provider in calls


def test_direct_injury_feed_replaces_fallback_when_available_again(tmp_path, monkeypatch):
    path = tmp_path / "nba.db"
    now = datetime(2026, 10, 29, 12, tzinfo=UTC)
    set_state(
        path,
        "injury_snapshot",
        {
            "rows": [],
            "source": "SportsDataverse / ESPN",
            "source_updated": "2026-10-28T18:00Z",
            "source_as_of": "2026-10-28",
            "daily_snapshot": True,
        },
    )
    set_state(path, "injury_attempt", {"available": True, "errors": ["ESPN: ProviderError"]})
    monkeypatch.setattr("src.injuries.utc_now", lambda: now)
    calls = []

    class RecoveredClient:
        def get(self, provider, url, **kwargs):
            calls.append((provider, url))
            assert provider == "ESPN" and url.endswith("/nba/injuries")
            return {
                "injuries": [
                    {
                        "displayName": "Boston Celtics",
                        "injuries": [
                            {
                                "athlete": {"id": "100", "displayName": "Atleta de teste"},
                                "status": "Questionable",
                                "details": {},
                            }
                        ],
                    }
                ]
            }

    refresh_injuries(path, client=RecoveredClient())
    rows, state = injury_snapshot(path)
    assert len(calls) == 1
    assert state["source"] == "ESPN"
    assert not state["daily_snapshot"]
    assert not state["stale"]
    assert state["errors"] == []
    assert rows.iloc[0].status == "Questionável"


def test_matchups_retry_same_game_in_next_batch_after_connection_refusal(tmp_path, monkeypatch):
    path = tmp_path / "nba.db"
    now = datetime(2026, 10, 29, tzinfo=UTC)
    monkeypatch.setattr("src.live_types.current_season", lambda: "2026-27")
    monkeypatch.setattr("src.player_matchups.utc_now", lambda: now)
    monkeypatch.setattr(
        "src.player_matchups.read_assets",
        lambda _: pd.DataFrame(
            [
                {"tag": "nba_stats_schedules", "year": 2027, "relative_path": "schedule.parquet"},
            ]
        ),
    )
    monkeypatch.setattr(
        "src.player_matchups.pd.read_parquet",
        lambda _: pd.DataFrame(
            [
                {"game_id": "0022600001", "game_date": "2026-10-28", "home_wl": "W"},
            ]
        ),
    )
    connected = False
    calls = []

    def collect(db_path, game_id):
        calls.append(game_id)
        if not connected:
            raise ConnectionError("Conexão recusada nesta rede")
        return 3

    monkeypatch.setattr("src.player_matchups.collect_game_matchups", collect)
    assert collect_pending_matchups(path)["error"] == "ConnectionError"
    connected = True
    result = collect_pending_matchups(path)
    assert result == {"collected": 1, "rows": 3, "error": None}
    assert calls == ["0022600001", "0022600001"]


def test_jogo_encerrado_sem_box_score_e_consultado_de_novo(tmp_path, monkeypatch):
    from src.live_store import save_live_games

    path = tmp_path / "nba.db"
    now = datetime(2026, 12, 4, 17, tzinfo=UTC)
    set_state(path, "archive_next", now.timestamp() + 3600)
    monkeypatch.setattr("src.season_sync.utc_now", lambda: now)
    monkeypatch.setattr("src.live_store.utc_now", lambda: now)  # a limpeza de 7 dias usa o relógio
    monkeypatch.setattr("src.analysis_archive.run_daily_analysis", lambda _: {})
    # 02/12 encerrado sem jogadores (box score ainda não saíra); 01/12 completo não volta a ser pedido.
    save_live_games(path, [LiveGame("g2", "ESPN", "2026-12-02", "2026-27", "BOS", "NYK", "final", "x")])
    days = []

    def fetch(client, day, provider):
        days.append(day.isoformat())
        if provider == "NBA":
            raise ProviderError("NBA: HTTP 403.")
        return []

    monkeypatch.setattr("src.season_sync.fetch_public_live", fetch)
    result = SeasonSync(path).run_once(date(2026, 12, 4))
    assert "2026-12-02" in result["result_days_checked"] and "2026-12-02" in days
    assert "2026-12-01" not in result["result_days_checked"]


def _nba_logs(day: str, home_pts: int = 4, minutes: int = 48) -> pd.DataFrame:
    """Log do stats.nba.com: 5 jogadores por time, estatísticas coerentes (2 cestas, 1+1 rebotes)."""
    rows = []
    for team, home, pts in (("BOS", True, home_pts), ("NYK", False, 2)):
        for i in range(5):
            fgm = pts // 2 if i == 0 else 1
            rows.append(dict(game_id="0022600999", game_date=pd.Timestamp(day), season="2026-27",
                             player_id=(100 if home else 200) + i, player_name=f"{team} {i}", team=team,
                             opponent="NYK" if home else "BOS", is_home=home, minutes=minutes,
                             pts=2 * fgm, oreb=1, dreb=1, reb=2, ast=0, stl=0, blk=0, tov=0, pf=0,
                             fgm=fgm, fga=fgm + 1, fg3m=0, fg3a=0, ftm=0, fta=0))  # fmt: skip
    return pd.DataFrame(rows)


def test_finals_do_nba_api_passam_na_validacao_e_inferem_prorrogacao():
    from src.live_store import validate_final
    from src.nba_client import finals_from_logs

    (game,) = finals_from_logs(_nba_logs("2026-12-02"), {"2026-12-02"}, "agora")
    validate_final(game)
    assert (game.home, game.away, game.home_score, game.away_score, game.period) == ("BOS", "NYK", 12, 10, 4)
    (overtime,) = finals_from_logs(_nba_logs("2026-12-02", minutes=53), {"2026-12-02"}, "agora")
    assert overtime.period == 5  # 265 minutos por time: uma prorrogação
    assert finals_from_logs(_nba_logs("2026-12-02"), {"2026-12-03"}, "agora") == []


def test_monitor_completa_pelo_nba_api_o_que_a_espn_nao_trouxe(tmp_path, monkeypatch):
    import sqlite3

    from src.live_store import save_live_games

    path = tmp_path / "nba.db"
    now = datetime(2026, 12, 4, 17, tzinfo=UTC)
    set_state(path, "archive_next", now.timestamp() + 3600)
    monkeypatch.setattr("src.season_sync.utc_now", lambda: now)
    monkeypatch.setattr("src.live_store.utc_now", lambda: now)  # a limpeza de 7 dias usa o relógio
    monkeypatch.setattr("src.analysis_archive.run_daily_analysis", lambda _: {})
    final = LiveGame("g2", "ESPN", "2026-12-02", "2026-27", "BOS", "NYK", "final", "x")
    save_live_games(path, [final])
    # A ESPN tem o placar, mas não o box score (o caso real de 02/12).
    espn = lambda client, day, provider: [final] if day.isoformat() == final.day else []  # noqa: E731
    monkeypatch.setattr("src.season_sync.fetch_public_live", espn)
    calls = []
    monkeypatch.setattr(
        "src.nba_client.fetch_player_season_logs", lambda *a, **k: calls.append(1) or _nba_logs("2026-12-02")
    )
    first = SeasonSync(path).run_once(date(2026, 12, 4))
    assert first["changed_games"] == 1 and len(calls) == 1
    with sqlite3.connect(path) as connection:
        stored = pd.read_sql_query("SELECT team, pts FROM player_game_stats", connection)
    assert set(stored["team"]) == {"BOS", "NYK"} and stored["pts"].sum() == 22
    SeasonSync(path).run_once(date(2026, 12, 4))
    assert len(calls) == 1  # já gravado: não consulta de novo
