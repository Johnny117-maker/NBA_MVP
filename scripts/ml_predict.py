"""Projeções do motor de aprendizado para os jogos do dia (só mercados com modelo aprovado).

Uso: python scripts/ml_predict.py [--day 2026-12-03] [--no-download]
Grava no estado do banco; o board passa a usá-las na próxima montagem.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.betting.service import today_et  # noqa: E402
from src.logging_setup import configure_logging  # noqa: E402
from src.ml.inference import run_projections  # noqa: E402
from src.store import DEFAULT_DB_PATH  # noqa: E402


def main() -> None:
    configure_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--day", type=date.fromisoformat, default=None)
    parser.add_argument("--no-download", action="store_true")
    args = parser.parse_args()
    report = run_projections(args.db, args.day or today_et(), download=not args.no_download)
    print(json.dumps(report, ensure_ascii=False, indent=1, default=str), flush=True)


if __name__ == "__main__":
    main()
