"""Avalia as capturas pré-jogo (branch codex/daily-archive) contra os resultados reais.

Uso:
    git clone --depth 1 --branch codex/daily-archive <repo> archive-clone
    python scripts/evaluate_archive.py --archive archive-clone/archive --db data/nba.db \
        --output reports/avaliacao_props.csv

Mede, para PTS: erro médio, viés, cobertura da faixa P10-P90, acerto do lado contra a linha de
referência do próprio modelo (não é linha de casa) e calibração das probabilidades. Para times:
acerto do favorito e Brier.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.nba_teams import TEAM_ABBREVIATION_TO_NAME  # noqa: E402


def _payload(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))["payload"]


def _phase(payload: dict) -> str:
    return payload.get("phase", "initial")


def load_props(archive: Path, phase: str = "initial") -> pd.DataFrame:
    actual = {}
    for path in archive.glob("results/*/*.json"):
        payload = _payload(path)
        for record in payload["records"]:
            outcome = record["outcome"]
            actual[(payload["game_key"], record["player_id"])] = (
                outcome.get("status"),
                (outcome.get("actual") or {}).get("pts"),
            )
    rows = []
    for path in archive.glob("days/*/*.json"):
        if path.name == "manifest.json":
            continue
        payload = _payload(path)
        if _phase(payload) != phase:
            continue
        for player in payload["players"]:
            stat = player["stats"]["pts"]
            status, pts = actual.get((payload["game_key"], player["player_id"]), (None, None))
            rows.append(
                dict(
                    day=payload["day"],
                    game=payload["game_key"],
                    player=player["name"],
                    team=player["team"],
                    model=(payload.get("model") or {}).get("id", ""),
                    proj=stat["projected"],
                    bayes=stat["bayes"],
                    low=stat["low"],
                    high=stat["high"],
                    line=stat["line"],
                    p_over=stat["over"],
                    p_under=stat["under"],
                    status=status,
                    pts=pts,
                )
            )
    frame = pd.DataFrame(rows)
    frame["day"] = pd.to_datetime(frame["day"])
    return frame


def load_team_picks(archive: Path, db: Path, phase: str = "initial") -> pd.DataFrame:
    rows = []
    for path in archive.glob("days/*/*.json"):
        if path.name == "manifest.json":
            continue
        payload = _payload(path)
        if _phase(payload) != phase:
            continue
        pick = payload.get("team_pick") or {}
        if pick.get("prediction"):
            rows.append(
                dict(
                    day=payload["day"],
                    home=TEAM_ABBREVIATION_TO_NAME.get(payload["home"], payload["home"]),
                    away=TEAM_ABBREVIATION_TO_NAME.get(payload["away"], payload["away"]),
                    p_home=1 - pick["prediction"]["away_win_probability"],
                    confidence=pick.get("confidence"),
                )
            )
    if not rows:
        return pd.DataFrame()
    with sqlite3.connect(db) as connection:
        games = pd.read_sql(
            "select game_date as day, home_team, away_team, home_points, away_points from games", connection
        )
    merged = pd.DataFrame(rows).merge(
        games, left_on=["day", "home", "away"], right_on=["day", "home_team", "away_team"]
    )
    merged = merged.dropna(subset=["home_points"])
    merged["home_won"] = (merged["home_points"] > merged["away_points"]).astype(int)
    merged["p_favorite"] = np.maximum(merged["p_home"], 1 - merged["p_home"])
    merged["hit"] = (merged["p_home"] >= 0.5) == merged["home_won"].eq(1)
    return merged


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--archive", type=Path, required=True, help="Pasta archive/ da branch codex/daily-archive"
    )
    parser.add_argument("--db", type=Path, required=True, help="nba.db com os placares (tabela games)")
    parser.add_argument("--output", type=Path, help="CSV linha a linha das projeções avaliadas")
    parser.add_argument("--phase", choices=["initial", "final"], default="initial", help="Fase da captura")
    args = parser.parse_args()

    props = load_props(args.archive, args.phase)
    played = props[props["status"].eq("Jogou") & props["pts"].notna()].copy()
    played["err"] = played["pts"] - played["proj"]
    played["side"] = np.where(played["p_over"] >= played["p_under"], "OVER", "UNDER")
    played["p_side"] = played[["p_over", "p_under"]].max(axis=1)
    played["hit"] = np.where(
        played["side"].eq("OVER"), played["pts"] > played["line"], played["pts"] < played["line"]
    )
    played["inside"] = played["pts"].between(played["low"], played["high"])
    played["week"] = played["day"].dt.to_period("W-SUN").dt.start_time.dt.date
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        played.to_csv(args.output, index=False, encoding="utf-8")

    print(
        f"Capturas: {props['day'].nunique()} dias, {props['game'].nunique()} jogos, {len(props)} projeções; "
        f"{len(played)} com resultado. Período {props['day'].min().date()} a {props['day'].max().date()}"
    )
    print("\n=== PTS geral ===")
    print(
        f"Erro médio {played['err'].abs().mean():.2f}"
        f" | só Bayes {(played['pts'] - played['bayes']).abs().mean():.2f}"
        f" | viés {played['err'].mean():+.2f} | dentro P10-P90 {played['inside'].mean():.0%}"
        f" | acerto do lado (linha de referência) {played['hit'].mean():.1%}"
    )
    print("\n=== Por semana ===")
    weekly = played.groupby("week").agg(
        jogos=("game", "nunique"),
        n=("pts", "size"),
        erro=("err", lambda e: e.abs().mean()),
        vies=("err", "mean"),
        faixa=("inside", "mean"),
        acerto=("hit", "mean"),
    )
    print(weekly.round(3).to_string())
    print("\n=== Calibração: chance do lado escolhido x acerto real ===")
    bands = pd.cut(played["p_side"], [0.5, 0.55, 0.6, 0.65, 0.7, 0.8, 1.0], include_lowest=True)
    calibration = played.groupby(bands, observed=True).agg(
        n=("hit", "size"), prevista=("p_side", "mean"), real=("hit", "mean")
    )
    print(calibration.round(3).to_string())
    print("\n=== Por faixa de projeção ===")
    groups = pd.cut(played["proj"], [0, 10, 20, 25, 60], labels=["<10", "10-20", "20-25", "25+"])
    by_group = played.groupby(groups, observed=True).agg(
        n=("err", "size"), erro=("err", lambda e: e.abs().mean()), acerto=("hit", "mean")
    )
    print(by_group.round(3).to_string())
    print("\n=== Palpites com chance >= 60% por semana ===")
    strong = played[played["p_side"] >= 0.60]
    strong_weekly = strong.groupby("week").agg(
        n=("hit", "size"), acerto=("hit", "mean"), prevista=("p_side", "mean")
    )
    print(strong_weekly.round(3).to_string())

    teams = load_team_picks(args.archive, args.db, args.phase)
    if not teams.empty:
        print("\n=== Vencedores ===")
        brier = ((teams["p_home"] - teams["home_won"]) ** 2).mean()
        print(
            f"{len(teams)} jogos | acerto do favorito {teams['hit'].mean():.1%}"
            f" | Brier {brier:.3f} (50% = 0.250)"
        )
        print(
            teams.groupby("confidence")
            .agg(n=("hit", "size"), acerto=("hit", "mean"), prevista=("p_favorite", "mean"))
            .round(3)
            .to_string()
        )


if __name__ == "__main__":
    main()
