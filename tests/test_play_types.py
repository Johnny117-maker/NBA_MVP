import pandas as pd

from src import play_types
from src.play_types import (
    PLAY_TYPE_COLUMNS,
    POSITION_COLUMNS,
    fetch_play_types,
    fetch_positions,
    load_play_types,
    load_positions,
    store,
    team_defense_ranks,
)

STATS = {"PERCENTILE": 0.5, "GP": 10, "POSS_PCT": 0.2, "PPP": 1.1, "POSS": 50, "PTS": 55}


class FakeSynergy:
    calls: list[dict] = []

    def __init__(self, **kwargs):
        FakeSynergy.calls.append(kwargs)
        self.kwargs = kwargs

    def get_data_frames(self):
        team = {"TEAM_ID": 1610612738, "TEAM_ABBREVIATION": "BOS", "TEAM_NAME": "Boston Celtics"}
        if self.kwargs["player_or_team_abbreviation"] == "P":
            row = {"PLAYER_ID": 1628369, "PLAYER_NAME": "Jayson Tatum", **team, **STATS}
        else:
            row = {**team, **STATS}
        return [pd.DataFrame([{**row, "PLAY_TYPE": self.kwargs["play_type_nullable"], "FGM": 1}])]


def test_fetch_play_types_normalizes_players_and_teams(monkeypatch):
    FakeSynergy.calls = []
    monkeypatch.setattr(play_types.synergyplaytypes, "SynergyPlayTypes", FakeSynergy)
    data = fetch_play_types("2026-27", sleep=lambda seconds: None)

    assert list(data.columns) == PLAY_TYPE_COLUMNS
    assert len(FakeSynergy.calls) == 22
    assert {(c["player_or_team_abbreviation"], c["type_grouping_nullable"]) for c in FakeSynergy.calls} == {
        ("P", "offensive"),
        ("T", "defensive"),
    }
    assert all(c["per_mode_simple"] == "Totals" for c in FakeSynergy.calls)
    assert data.groupby("kind").size().to_dict() == {"player_offense": 11, "team_defense": 11}
    player = data[data["kind"].eq("player_offense") & data["play_type"].eq("Isolation")].iloc[0]
    assert (player["player_id"], player["team"], player["games"]) == (1628369, "BOS", 10)
    assert (player["possessions"], player["ppp"], player["frequency"]) == (50.0, 1.1, 0.2)
    team = data[data["kind"].eq("team_defense")]
    assert team["player_id"].isna().all() and team["player_name"].isna().all()
    assert team["season"].eq("2026-27").all()


def test_fetch_positions_joins_names_and_keeps_missing_team(monkeypatch):
    raw = pd.DataFrame(
        {
            "PERSON_ID": [1, 2],
            "PLAYER_FIRST_NAME": ["Nikola", "Free"],
            "PLAYER_LAST_NAME": ["Jokic", "Agent"],
            "TEAM_ABBREVIATION": ["DEN", None],
            "POSITION": ["C", "G-F"],
        }
    )

    class FakeIndex:
        def __init__(self, **kwargs):
            pass

        def get_data_frames(self):
            return [raw]

    monkeypatch.setattr(play_types.playerindex, "PlayerIndex", FakeIndex)
    data = fetch_positions("2026-27")
    assert list(data.columns) == POSITION_COLUMNS
    assert data["player_name"].tolist() == ["Nikola Jokic", "Free Agent"]
    assert data["position"].tolist() == ["C", "G-F"]
    assert pd.isna(data.loc[1, "team"])


def _defense(rows):
    return pd.DataFrame(
        [
            {"kind": "team_defense", "play_type": p, "team": t, "possessions": poss, "ppp": ppp}
            for p, t, poss, ppp in rows
        ]
    )


def test_team_defense_ranks_orders_by_ppp_with_ties_and_min_possessions():
    data = _defense(
        [
            ("Isolation", "BOS", 30, 0.9),
            ("Isolation", "NYK", 25, 1.2),
            ("Isolation", "MIA", 40, 1.2),  # empate com NYK
            ("Isolation", "LAL", 19, 2.0),  # abaixo do mínimo de posses
            ("Cut", "BOS", 20, 1.3),
        ]
    )
    data = pd.concat([data, data.assign(kind="player_offense", ppp=9.9)], ignore_index=True)
    ranks = team_defense_ranks(data)

    iso = ranks[ranks["play_type"].eq("Isolation")].set_index("team")
    assert iso["rank"].to_dict() == {"NYK": 1, "MIA": 1, "BOS": 3}
    assert iso["teams"].eq(3).all()
    assert "LAL" not in iso.index
    cut = ranks[ranks["play_type"].eq("Cut")]
    assert cut[["team", "rank", "teams"]].values.tolist() == [["BOS", 1, 1]]
    assert ranks["kind"].eq("team_defense").all()


def test_load_without_files_returns_empty_with_columns(tmp_path):
    assert load_play_types("2026-27", tmp_path).empty
    assert list(load_play_types("2026-27", tmp_path).columns) == PLAY_TYPE_COLUMNS
    assert list(load_positions(tmp_path).columns) == POSITION_COLUMNS


def test_store_round_trip_by_final_year(monkeypatch, tmp_path):
    monkeypatch.setattr(play_types.synergyplaytypes, "SynergyPlayTypes", FakeSynergy)
    data = fetch_play_types("2026-27", sleep=lambda seconds: None)
    positions = pd.DataFrame([{"player_id": 1, "player_name": "A B", "team": "BOS", "position": "G"}])
    store({"play_types": data, "positions": positions}, "2026-27", tmp_path)

    folder = tmp_path / "nba_stats_play_types"
    assert sorted(p.name for p in folder.iterdir()) == ["play_types_2027.parquet", "positions.parquet"]
    pd.testing.assert_frame_equal(load_play_types("2026-27", tmp_path), data)
    assert load_positions(tmp_path)["position"].tolist() == ["G"]
