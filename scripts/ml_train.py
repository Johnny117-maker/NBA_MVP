"""Rodada completa do motor de aprendizado: walk-forward em todos os mercados e registro do experimento.

Uso: python scripts/ml_train.py [--markets pts reb] [--learners ridge xgboost] [--no-download] [--explorar]
`--explorar`: testa a ideia só em jogos que outras tentativas já viram; fica registrada, não gasta a janela
reservada e não promove. Sem ela, a rodada usa os jogos novos, e eles deixam de ser prova para a próxima.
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
from src.ml.registry import production_model, register_experiment, seen_until  # noqa: E402
from src.ml.walkforward import MARKETS, default_folds, run_market  # noqa: E402
from src.store import DEFAULT_DB_PATH  # noqa: E402


def main() -> None:
    configure_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--markets", nargs="+", default=list(MARKETS))
    parser.add_argument("--learners", nargs="+", default=list(LEARNERS))
    parser.add_argument("--no-download", action="store_true")
    parser.add_argument("--explorar", action="store_true")
    args = parser.parse_args()
    started = time.time()
    if not args.no_download:
        print(download_player_boxes(DEFAULT_DB_PATH), flush=True)
        print(download_player_boxes(DEFAULT_DB_PATH, tag=REPORT_TAG), flush=True)
    boxes = load_player_boxes(DEFAULT_DB_PATH)
    frame, features = build_features(boxes, load_injury_reports(DEFAULT_DB_PATH))
    features = production_features(features)
    out_dir = ml_dir()
    registry_path = out_dir / "registry.sqlite"
    if args.explorar:
        frame = frame.loc[frame["game_date"].le(seen_until(registry_path))]
    folds = default_folds(frame["game_date"].max())
    out_dir.mkdir(parents=True, exist_ok=True)
    reports, rows, current = [], [], []
    for market in args.markets:
        report, predictions = run_market(
            frame, features, market, folds, tuple(args.learners), progress=lambda m: print(m, flush=True)
        )
        reports.append(report)
        rows.append(predictions)
        if model := production_model(registry_path, market):
            # As mesmas janelas com as variáveis de hoje: é contra elas que o candidato precisa ganhar.
            in_use = [f for f in model["features"] if f not in (f"cur_{market}", f"ref_{market}")]
            if set(in_use) == set(features):
                current.append(predictions)
            elif set(in_use) <= set(frame.columns):
                current.append(run_market(frame, in_use, market, folds, tuple(args.learners))[1])
            else:  # variável que saiu do código: o site já serve o método atual neste mercado
                current.append(predictions.assign(p_selected=predictions["p_metodo_atual"]))
    import pandas as pd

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
        "learners": args.learners,
        "seconds": round(time.time() - started),
    }
    (out_dir / "report.json").write_text(json.dumps(payload, default=float), encoding="utf-8")
    experiment = register_experiment(
        registry_path, payload, predictions, pd.concat(current, ignore_index=True) if current else None
    )
    print(json.dumps(experiment["decisions"], ensure_ascii=False, indent=1), flush=True)
    print(f"Concluído em {payload['seconds']}s", flush=True)


if __name__ == "__main__":
    main()
