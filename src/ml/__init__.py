"""Motor de aprendizado: memória de previsões, histórico, validação walk-forward e registro."""

import os
from pathlib import Path

from ..app_paths import data_path


def ml_dir() -> Path:
    """Pasta dos artefatos do motor (relatório, previsões de teste, registro). `NBA_ML_DIR` troca."""
    return Path(os.environ.get("NBA_ML_DIR") or data_path("ml"))
