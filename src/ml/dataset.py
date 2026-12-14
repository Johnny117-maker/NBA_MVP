"""Histórico de box scores de jogadores (ESPN via sportsdataverse) para pesquisa e treino.

Usa o mesmo acervo público e o mesmo downloader verificado de `history_sources` (tamanho, SHA-256 e
formato parquet conferidos). Fica fora do `nba.db` para não alterar as páginas atuais.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from ..history_sources import discover_releases, download_asset, select_assets
from ..history_store import history_root
from ..live_providers import team_code
from ..live_types import EASTERN

TAG = "espn_nba_player_boxscores"
REPORT_TAG = "nba_stats_injury_report"  # versões do boletim oficial de lesões (variáveis de desfalques)
# Temporada 2020-21: no walk-forward pareado (2026-12-13) ganhou de 2022-23 nos 4 mercados
# (MAE pts −0,10%, ast −0,19%, pra −0,08%; reb neutro) e alonga o histórico dos atributos.
# Começar em 2018-19 não ganha mais e dobra o tempo de treino.
FIRST_YEAR = 2021
STATS = ("pts", "reb", "ast", "stl", "blk", "tov", "fg3m")
COLUMNS = {
    "athlete_id": "player_id",
    "athlete_display_name": "player_name",
    "athlete_position_abbreviation": "position",
    "points": "pts",
    "rebounds": "reb",
    "assists": "ast",
    "steals": "stl",
    "blocks": "blk",
    "turnovers": "tov",
    "three_point_field_goals_made": "fg3m",
    "three_point_field_goals_attempted": "fg3a",
    "field_goals_made": "fgm",
    "field_goals_attempted": "fga",
    "free_throws_made": "ftm",
    "free_throws_attempted": "fta",
    "offensive_rebounds": "oreb",
    "defensive_rebounds": "dreb",
}


def download_player_boxes(
    db_path: str | Path, first_year: int = FIRST_YEAR, last_year: int | None = None, tag: str = TAG
) -> dict:
    """Baixa (ou confirma em cache) os arquivos do acervo `tag` (box scores de jogadores, por padrão)
    das temporadas pedidas."""
    try:
        catalog = discover_releases(db_path)
    except (requests.RequestException, ValueError):
        # Limite da API do GitHub: o catálogo salvo serve, pois o download confere tamanho e formato.
        cached = history_root(db_path) / "catalog.json"
        if not cached.exists():
            raise
        catalog = json.loads(cached.read_text(encoding="utf-8"))
    releases = [r for r in catalog if r.get("tag_name", r.get("tag")) == tag]
    assets = select_assets(releases, first_year, last_year or 9999)
    result: dict = {"downloaded": 0, "cached": 0, "files": []}
    for asset in assets:
        item = download_asset(db_path, asset)
        result[item["status"]] += 1
        result["files"].append(asset.name)
    return result


def _normalize(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame.loc[frame["season_type"].isin([2, 3]) & frame["athlete_id"].notna()].rename(columns=COLUMNS)
    out = frame[["game_id", "season", "season_type", *COLUMNS.values()]].copy()
    out["player_id"] = out["player_id"].astype("int64")
    out["game_date"] = pd.to_datetime(frame["game_date"]).dt.normalize()
    # Início do jogo no horário do leste dos EUA, sem fuso: mesmo relógio do boletim oficial.
    tipoff = pd.to_datetime(
        frame.get("game_date_time", pd.Series(pd.NaT, index=frame.index)), utc=True, errors="coerce"
    )
    out["tipoff"] = tipoff.dt.tz_convert(EASTERN).dt.tz_localize(None).astype("datetime64[ns]")
    out["team"] = frame["team_abbreviation"].map(team_code)
    out["opponent"] = frame["opponent_team_abbreviation"].map(team_code)
    out["home"] = frame["home_away"].eq("home").astype(int)
    out["starter"] = frame["starter"].fillna(False).astype(bool).astype(int)
    out["playoffs"] = frame["season_type"].eq(3).astype(int)
    out["minutes"] = pd.to_numeric(frame["minutes"], errors="coerce")
    out["reason"] = frame["reason"].fillna("").astype(str)
    out["played"] = (~frame["did_not_play"].fillna(False).astype(bool)) & out["minutes"].gt(0)
    out["team_score"] = pd.to_numeric(frame["team_score"], errors="coerce")
    out["opp_score"] = pd.to_numeric(frame["opponent_team_score"], errors="coerce")
    numeric = [c for c in COLUMNS.values() if c not in {"player_id", "player_name", "position"}]
    out[numeric] = out[numeric].apply(pd.to_numeric, errors="coerce")
    return out.loc[out["team"].ne("") & out["opponent"].ne("")]


def load_player_boxes(db_path: str | Path, first_year: int = FIRST_YEAR) -> pd.DataFrame:
    """Uma linha por jogador e jogo (inclusive quem não jogou), em ordem cronológica."""
    folder = history_root(db_path) / TAG
    files = sorted(
        f for f in folder.glob("player_box_*.parquet") if int(f.stem.rsplit("_", 1)[1]) >= first_year
    )
    if not files:
        return pd.DataFrame()
    frame = _normalize(pd.concat([pd.read_parquet(f) for f in files], ignore_index=True))
    frame = frame.drop_duplicates(["game_id", "player_id"]).sort_values(["game_date", "game_id", "player_id"])
    frame["pra"] = frame["pts"] + frame["reb"] + frame["ast"]
    frame["margin"] = frame["team_score"] - frame["opp_score"]
    frame["minutes"] = frame["minutes"].where(frame["played"], 0.0)
    frame.loc[~frame["played"], list(STATS) + ["pra"]] = np.nan
    return frame.reset_index(drop=True)


def load_injury_reports(db_path: str | Path, first_year: int = FIRST_YEAR) -> pd.DataFrame:
    """Versões históricas do boletim oficial (`REPORT_TAG`), no formato de `official_injuries.COLUMNS`."""
    from ..official_injuries import COLUMNS, history_reports

    folder = history_root(db_path) / REPORT_TAG
    files = sorted(
        f for f in folder.glob("injury_report_*.parquet") if int(f.stem.rsplit("_", 1)[1]) >= first_year
    )
    if not files:
        return pd.DataFrame(columns=COLUMNS)
    return history_reports(pd.concat([pd.read_parquet(f) for f in files], ignore_index=True))
