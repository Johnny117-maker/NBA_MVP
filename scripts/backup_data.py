"""Backup diário dos bancos que não se reconstroem a partir das fontes públicas.

Apostas (bet_tracker), memória de previsões, registro de modelos e análises pré-jogo.
Cópia consistente pela API de backup do SQLite, mesmo com o app aberto.
Guarda uma pasta por dia em `<destino>/AAAA-MM-DD/` e apaga as mais antigas que `--keep`.
Código de saída: 0 = tudo copiado (ou nada a copiar); 1 = algum banco falhou.
"""

from __future__ import annotations

import argparse
import logging
import shutil
import sqlite3
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.app_paths import data_path, state_root  # noqa: E402
from src.logging_setup import configure_logging  # noqa: E402
from src.ml import ml_dir  # noqa: E402
from src.ml.tracking import predictions_path  # noqa: E402
from src.serving_bundle import _backup  # noqa: E402

logger = logging.getLogger("backup_data")


def sources() -> dict[str, Path]:
    return {
        "bet_tracker.sqlite": data_path("bet_tracker.sqlite"),
        "predictions.sqlite": predictions_path(),
        "registry.sqlite": ml_dir() / "registry.sqlite",
        "nba_analysis.sqlite": data_path("nba_analysis.sqlite"),
    }


def run_backup(destination: Path, keep: int, today: date | None = None) -> list[str]:
    """Copia os bancos existentes para `destination/<dia>`; devolve os nomes que falharam."""
    folder = destination / (today or date.today()).isoformat()
    failed = []
    for name, source in sources().items():
        if not source.is_file():
            continue
        try:
            _backup(source, folder / name)
        except sqlite3.Error:
            logger.exception("Backup de %s falhou", source)
            failed.append(name)
    days = sorted(p for p in destination.glob("????-??-??") if p.is_dir())
    for old in days[: max(0, len(days) - keep)]:
        shutil.rmtree(old)
    return failed


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", type=Path, default=state_root() / "backups")
    parser.add_argument("--keep", type=int, default=14, help="dias de backup a manter")
    args = parser.parse_args(argv)
    failed = run_backup(args.dest, max(1, args.keep))
    logger.info("Backup em %s; falhas: %s", args.dest, failed or "nenhuma")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
