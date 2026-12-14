"""Rodada completa do motor de aprendizado: walk-forward em todos os mercados e registro do experimento.

Uso: python scripts/ml_train.py [--markets pts reb] [--learners ridge xgboost] [--no-download]
Gera data/ml/report.json e data/ml/test_predictions.parquet e grava o experimento no registro.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.logging_setup import configure_logging  # noqa: E402
from src.ml import ml_dir  # noqa: E402
from src.ml.dataset import (  # noqa: E402
    REPORT_TAG,
    download_player_boxes,
    load_injury_reports,
    load_player_boxes,
)
from src.ml.features import build_features, production_features  # noqa: E402
from src.ml.models import LEARNERS  # noqa: E402
from src.ml.walkforward import MARKETS, default_folds, run_market  # noqa: E402
from src.store import DEFAULT_DB_PATH  # noqa: E402


def main() -> None:
    configure_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--markets", nargs="+", default=list(MARKETS))
    parser.add_argument("--learners", nargs="+", default=list(LEARNERS))
    parser.add_argument("--no-download", action="store_true")
    args = parser.parse_args()
    started = time.time()
    if not args.no_download:
        print(download_player_boxes(DEFAULT_DB_PATH), flush=True)
        print(download_player_boxes(DEFAULT_DB_PATH, tag=REPORT_TAG), flush=True)
    boxes = load_player_boxes(DEFAULT_DB_PATH)
    frame, features = build_features(boxes, load_injury_reports(DEFAULT_DB_PATH))
    features = production_features(features)
    folds = default_folds(frame["game_date"].max())
    out_dir = ml_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    reports, rows = [], []
    for market in args.markets:
        report, predictions = run_market(
            frame, features, market, folds, tuple(args.learners), progress=lambda m: print(m, flush=True)
        )
        reports.append(report)
        rows.append(predictions)
    import pandas as pd

    from src.ml.registry import register_experiment

    predictions = pd.concat(rows, ignore_index=True)
    predictions.to_parquet(out_dir / "test_predictions.parquet", index=False)
    payload = {
        "created_at": pd.Timestamp.now(tz="UTC").isoformat(timespec="seconds"),
        "data": {
            "source": "ESPN via sportsdataverse (box scores de jogadores) + boletim oficial da NBA",
            "rows": int(len(frame)),
            "first_day": frame["game_date"].min().date().isoformat(),
            "last_day": frame["game_date"].max().date().isoformat(),
            "seasons": sorted(int(s) for s in frame["season"].unique()),
        },
        "features": features,
        "folds": [
            {"name": f.name, "start": f.start.date().isoformat(), "end": f.end.date().isoformat()}
            for f in folds
        ],
        "markets": reports,
        "seconds": round(time.time() - started),
    }
    (out_dir / "report.json").write_text(json.dumps(payload, default=float), encoding="utf-8")
    experiment = register_experiment(out_dir / "registry.sqlite", payload, predictions)
    print(json.dumps(experiment["decisions"], ensure_ascii=False, indent=1), flush=True)
    print(f"Concluído em {payload['seconds']}s", flush=True)


if __name__ == "__main__":
    main()
