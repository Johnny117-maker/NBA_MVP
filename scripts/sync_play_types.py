"""Baixa play types (Synergy) da temporada e posições dos jogadores e grava em parquet."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from src.current_roster import current_nba_season  # noqa: E402
from src.logging_setup import configure_logging  # noqa: E402
from src.play_types import play_types_path, positions_path, sync  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--season", default=current_nba_season(), help="Temporada no formato 2026-27.")
    args = parser.parse_args(argv)
    started = time.perf_counter()
    counts = sync(args.season)
    print(f"Temporada {args.season} ({time.perf_counter() - started:.1f}s)")
    for name, value in counts.items():
        print(f"  {name}: {value}")
    print(f"Gravado em {play_types_path(args.season)} e {positions_path()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
