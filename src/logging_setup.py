"""Configuração central de logging do NBA Analytics Lab.

O app (Streamlit) e os scripts chamam `configure_logging()` uma vez na partida.
O nível vem de NBA_LOG_LEVEL (DEBUG, INFO, WARNING, ERROR); o padrão é INFO.
Além do console, grava em `data/logs/<processo>.log` com rotação (5 MB × 3), para diagnosticar
falhas depois que a janela fecha. NBA_LOG_DIR troca a pasta; vazio desliga o arquivo.
"""

from __future__ import annotations

import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
LEVEL_ENV = "NBA_LOG_LEVEL"
DIR_ENV = "NBA_LOG_DIR"
MAX_BYTES = 5 * 1024 * 1024
BACKUP_COUNT = 3
_HANDLER_FLAG = "_nba_analytics_lab_handler"


def _resolve_level(level: int | str | None) -> int:
    value = level if level is not None else os.environ.get(LEVEL_ENV, "INFO")
    if isinstance(value, int):
        return value
    resolved = logging.getLevelName(str(value).strip().upper())
    return resolved if isinstance(resolved, int) else logging.INFO


def _process_name() -> str:
    """`uvicorn`, `streamlit`, `update_daily`…: um arquivo por tipo de processo.

    shortcut: dois processos do mesmo tipo ao mesmo tempo dividem o arquivo e a rotação pode falhar
    no Windows (o logging só avisa e segue); usar um arquivo por PID se isso virar rotina.
    """
    path = Path(sys.argv[0] or "python")
    return (path.parent.name if path.stem == "__main__" else path.stem) or "python"


def _file_handler() -> logging.Handler | None:
    from .deploy_mode import is_cloud

    configured = os.environ.get(DIR_ENV)
    if configured == "" or is_cloud():  # nuvem: disco somente leitura
        return None
    if configured:
        folder = Path(configured)
    else:
        from .app_paths import data_path

        folder = data_path("logs")
    try:
        folder.mkdir(parents=True, exist_ok=True)
        return RotatingFileHandler(
            folder / f"{_process_name()}.log",
            maxBytes=MAX_BYTES,
            backupCount=BACKUP_COUNT,
            encoding="utf-8",
            delay=True,
        )
    except OSError:
        return None


def configure_logging(level: int | str | None = None) -> logging.Logger:
    """Configura o logger raiz uma única vez (chamadas repetidas só atualizam o nível).

    Streamlit reexecuta o script a cada interação; por isso a função não duplica handlers.
    """
    root = logging.getLogger()
    resolved = _resolve_level(level)
    if not any(getattr(handler, _HANDLER_FLAG, False) for handler in root.handlers):
        for handler in (logging.StreamHandler(), _file_handler()):
            if handler is not None:
                handler.setFormatter(logging.Formatter(LOG_FORMAT))
                setattr(handler, _HANDLER_FLAG, True)
                root.addHandler(handler)
    root.setLevel(resolved)
    return root
