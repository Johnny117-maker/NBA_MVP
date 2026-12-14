"""Play types (Synergy) de jogadores e defesas de time, e posição dos jogadores, via nba_api.

Endpoints não oficiais do stats.nba.com (SynergyPlayTypes e PlayerIndex). Gravados em parquet em
`data/history/nba_stats_play_types/` (pasta própria, fora do catálogo do acervo público).
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path

import pandas as pd
import requests
from nba_api.stats.endpoints import playerindex, synergyplaytypes

from .app_paths import data_path
from .current_roster import current_nba_season
from .http_retry import retry_with_backoff

RETRY_ON = (requests.ConnectionError, requests.Timeout)
FOLDER = "nba_stats_play_types"
PAUSE_SECONDS = 0.8
MIN_DEFENSE_POSSESSIONS = 20

PLAY_TYPES = [
    "Isolation",
    "Transition",
    "PRBallHandler",
    "PRRollman",
    "Postup",
    "Spotup",
    "Handoff",
    "Cut",
    "OffScreen",
    "OffRebound",
    "Misc",
]
PLAY_TYPE_LABELS = {
    "Isolation": "Isolação",
    "Transition": "Transição",
    "PRBallHandler": "Pick & roll (condutor)",
    "PRRollman": "Pick & roll (roll man)",
    "Postup": "Jogo de costas",
    "Spotup": "Spot-up",
    "Handoff": "Handoff",
    "Cut": "Corte",
    "OffScreen": "Saída de bloqueio",
    "OffRebound": "Rebote ofensivo",
    "Misc": "Outros",
}
# kind -> (player_or_team_abbreviation, type_grouping_nullable)
KINDS = {"player_offense": ("P", "offensive"), "team_defense": ("T", "defensive")}

PLAY_TYPE_COLUMNS = [
    "season",
    "kind",
    "play_type",
    "player_id",
    "player_name",
    "team_id",
    "team",
    "games",
    "possessions",
    "points",
    "ppp",
    "frequency",
    "percentile",
]
POSITION_COLUMNS = ["player_id", "player_name", "team", "position"]

RAW_RENAME = {
    "PLAYER_ID": "player_id",
    "PLAYER_NAME": "player_name",
    "TEAM_ID": "team_id",
    "TEAM_ABBREVIATION": "team",
    "GP": "games",
    "POSS": "possessions",
    "PTS": "points",
    "PPP": "ppp",
    "POSS_PCT": "frequency",
    "PERCENTILE": "percentile",
}


def _empty(columns: list[str]) -> pd.DataFrame:
    return pd.DataFrame({column: pd.Series(dtype="object") for column in columns})


def normalize_play_types(raw: pd.DataFrame, season: str, kind: str, play_type: str) -> pd.DataFrame:
    """Resposta crua do SynergyPlayTypes -> colunas `PLAY_TYPE_COLUMNS` (time não tem PLAYER_*)."""
    data = raw.rename(columns=RAW_RENAME).reindex(columns=list(RAW_RENAME.values()))
    data.insert(0, "season", season)
    data.insert(1, "kind", kind)
    data.insert(2, "play_type", play_type)
    data["player_id"] = pd.to_numeric(data["player_id"], errors="coerce").astype("Int64")
    data["team_id"] = pd.to_numeric(data["team_id"], errors="coerce").astype("Int64")
    data["games"] = pd.to_numeric(data["games"], errors="coerce").astype("Int64")
    for column in ("possessions", "points", "ppp", "frequency", "percentile"):
        data[column] = pd.to_numeric(data[column], errors="coerce").astype(float)
    data["player_name"] = data["player_name"].astype("object").where(data["player_name"].notna(), None)
    return data[PLAY_TYPE_COLUMNS]


def fetch_play_types(
    season: str,
    timeout: int = 30,
    pause: float = PAUSE_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
) -> pd.DataFrame:
    """Baixa os 11 play types para jogadores (ataque) e times (defesa): 22 chamadas."""
    frames: list[pd.DataFrame] = []
    for kind, (who, grouping) in KINDS.items():
        for play_type in PLAY_TYPES:
            if frames:
                sleep(pause)  # não martelar o stats.nba.com
            response = retry_with_backoff(
                partial(
                    synergyplaytypes.SynergyPlayTypes,
                    season=season,
                    season_type_all_star="Regular Season",
                    per_mode_simple="Totals",
                    player_or_team_abbreviation=who,
                    type_grouping_nullable=grouping,
                    play_type_nullable=play_type,
                    timeout=timeout,
                ),
                attempts=3,
                base_delay=2.0,
                retry_on=RETRY_ON,
                label=f"nba_api SynergyPlayTypes {kind} {play_type} {season}",
            )
            frames.append(normalize_play_types(response.get_data_frames()[0], season, kind, play_type))
    data = pd.concat(frames, ignore_index=True)
    # Chave lógica: jogador trocado pode aparecer uma vez por time, por isso team_id entra na chave.
    return data.drop_duplicates(["kind", "play_type", "player_id", "team_id"], keep="last").reset_index(
        drop=True
    )


def fetch_positions(season: str | None = None, timeout: int = 30) -> pd.DataFrame:
    """Posição (G, F, C, G-F...) de cada jogador do PlayerIndex da temporada."""
    response = retry_with_backoff(
        lambda: playerindex.PlayerIndex(season=season or current_nba_season(), timeout=timeout),
        attempts=3,
        base_delay=2.0,
        retry_on=RETRY_ON,
        label="nba_api PlayerIndex",
    )
    raw = response.get_data_frames()[0]
    data = pd.DataFrame(
        {
            "player_id": pd.to_numeric(raw["PERSON_ID"], errors="coerce").astype("Int64"),
            "player_name": (raw["PLAYER_FIRST_NAME"].fillna("") + " " + raw["PLAYER_LAST_NAME"].fillna(""))
            .str.strip()
            .astype("object"),
            "team": raw["TEAM_ABBREVIATION"].replace("", None).astype("object"),
            "position": raw["POSITION"].replace("", None).astype("object"),
        }
    )
    return data.dropna(subset=["player_id"]).drop_duplicates("player_id").reset_index(drop=True)


def team_defense_ranks(play_types: pd.DataFrame) -> pd.DataFrame:
    """Defesas por play type com `rank` (1 = cede mais PPP) e `teams` (times com amostra).

    Times com menos de `MIN_DEFENSE_POSSESSIONS` posses no play type ficam de fora.
    """
    defense = play_types.loc[
        play_types["kind"].eq("team_defense") & (play_types["possessions"] >= MIN_DEFENSE_POSSESSIONS)
    ].copy()
    grouped = defense.groupby("play_type")["ppp"]
    defense["rank"] = grouped.rank(ascending=False, method="min").astype("Int64")
    defense["teams"] = grouped.transform("size").astype("Int64")
    return defense.sort_values(["play_type", "rank"]).reset_index(drop=True)


def _root(root: Path | None) -> Path:
    return (root if root is not None else data_path("history")) / FOLDER


def play_types_path(season: str, root: Path | None = None) -> Path:
    return _root(root) / f"play_types_{int(season[:4]) + 1}.parquet"


def positions_path(root: Path | None = None) -> Path:
    return _root(root) / "positions.parquet"


def _write_atomic(frame: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".parquet.tmp")
    try:
        frame.to_parquet(temporary, index=False)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def store(frames: dict[str, pd.DataFrame], season: str, root: Path | None = None) -> None:
    """Grava `frames["play_types"]` e/ou `frames["positions"]` (escrita atômica)."""
    if "play_types" in frames:
        _write_atomic(frames["play_types"][PLAY_TYPE_COLUMNS], play_types_path(season, root))
    if "positions" in frames:
        _write_atomic(frames["positions"][POSITION_COLUMNS], positions_path(root))


def load_play_types(season: str, root: Path | None = None) -> pd.DataFrame:
    path = play_types_path(season, root)
    return pd.read_parquet(path) if path.exists() else _empty(PLAY_TYPE_COLUMNS)


def load_positions(root: Path | None = None) -> pd.DataFrame:
    path = positions_path(root)
    return pd.read_parquet(path) if path.exists() else _empty(POSITION_COLUMNS)


def sync(season: str, root: Path | None = None) -> dict[str, int]:
    """Baixa e grava play types da temporada e posições; devolve as contagens."""
    play_types = fetch_play_types(season)
    positions = fetch_positions()
    store({"play_types": play_types, "positions": positions}, season, root)
    return {
        **{kind: int((play_types["kind"] == kind).sum()) for kind in KINDS},
        "play_types": int(play_types["play_type"].nunique()),
        "positions": int(positions["position"].notna().sum()),
    }
