"""Boletim oficial de lesões da NBA (PDF público, uma versão a cada 30 min, horário do leste dos EUA).

Alimenta as variáveis pré-jogo de desfalques do motor de ML (`ml.features.report_features`). As versões
baixadas ficam no banco de estado, para a projeção do dia e para auditorias. Qualquer falha de rede ou
de leitura deixa o dia sem boletim (variáveis vazias); nunca interrompe a rotina.
"""

from __future__ import annotations

import io
import logging
import re
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import requests

from .live_providers import team_code
from .live_types import EASTERN, utc_now
from .nba_teams import TEAM_ABBREVIATION_TO_NAME
from .source_health import record_source_result

logger = logging.getLogger(__name__)

SOURCE = "Boletim oficial de lesões (NBA)"
URL = "https://ak-static.cms.nba.com/referee/injury/Injury-Report_{stamp}.pdf"
COLUMNS = ["report_datetime", "game_date", "matchup", "team", "player", "status"]
STATUSES = {"Out", "Doubtful", "Questionable", "Probable", "Available"}
NOT_SUBMITTED = "NOT YET SUBMITTED"
HEADERS = ("GameDate", "GameTime", "Matchup", "Team", "PlayerName", "CurrentStatus", "Reason")
# O PDF perde os espaços ("BostonCeltics"): compara nomes de time sem espaços nem pontuação.
_TEAMS = {re.sub(r"[^A-Z0-9]", "", name.upper()): code for code, name in TEAM_ABBREVIATION_TO_NAME.items()}
MAX_SLOTS = 48  # volta até 24 h procurando a última versão publicada


def report_url(slot: datetime) -> str:
    """URL da versão do horário `slot` (leste dos EUA), ex.: Injury-Report_2026-12-13_05_00PM.pdf."""
    half = "AM" if slot.hour < 12 else "PM"
    return URL.format(stamp=f"{slot:%Y-%m-%d}_{(slot.hour % 12) or 12:02d}_{slot.minute:02d}{half}")


def _team(raw: str) -> str:
    return _TEAMS.get(re.sub(r"[^A-Z0-9]", "", raw.upper()), "") or team_code(raw)


def _lines(words: list[dict]) -> list[list[dict]]:
    """Palavras agrupadas por linha (mesma altura, tolerância de 2 pt), da esquerda para a direita."""
    lines: list[list[dict]] = []
    for word in sorted(words, key=lambda w: (w["top"], w["x0"])):
        if lines and abs(word["top"] - lines[-1][0]["top"]) < 2:
            lines[-1].append(word)
        else:
            lines.append([word])
    return [sorted(line, key=lambda w: w["x0"]) for line in lines]


def parse_words(pages: list[list[dict]], report_datetime: datetime) -> pd.DataFrame:
    """Linhas do boletim a partir das palavras de cada página (`pdfplumber.extract_words`).

    As colunas saem da posição x do cabeçalho; linhas em branco herdam data, confronto e time da anterior.
    Só vira linha quem tem nome "Sobrenome, Nome" e status conhecido, o que descarta título, rodapé e as
    continuações de motivos em várias linhas. Time sem boletim enviado vira status `NOT_SUBMITTED`.
    """
    starts: list[tuple[float, str]] = []
    current: dict[str, str | None] = {"GameDate": None, "Matchup": None, "Team": None}
    rows = []
    for words in pages:
        for line in _lines(words):
            texts = [w["text"] for w in line]
            if "PlayerName" in texts and "CurrentStatus" in texts:
                starts = [(w["x0"], w["text"]) for w in line if w["text"] in HEADERS]
                continue
            if not starts:
                continue
            cells: dict[str, str] = {}
            for word in line:
                column = [name for x0, name in starts if x0 <= word["x0"] + 3]
                if column:
                    cells[column[-1]] = (cells.get(column[-1], "") + " " + word["text"]).strip()
            if re.fullmatch(r"\d{2}/\d{2}/\d{4}", cells.get("GameDate", "")):
                current["GameDate"] = cells["GameDate"]
            if re.fullmatch(r"[A-Z]{3}@[A-Z]{3}", cells.get("Matchup", "")):
                current["Matchup"] = cells["Matchup"]
            if code := _team(cells.get("Team", "")):
                current["Team"] = code
            if None in current.values():
                continue
            player, status = cells.get("PlayerName", ""), cells.get("CurrentStatus", "")
            reason = re.sub(r"\s", "", cells.get("Reason", "")).upper()
            if "," in player and status in STATUSES:
                rows.append({**current, "player": player, "status": status})
            elif code and not player and reason == NOT_SUBMITTED.replace(" ", ""):
                rows.append({**current, "player": None, "status": NOT_SUBMITTED})
    frame = pd.DataFrame(rows, columns=["GameDate", "Matchup", "Team", "player", "status"])
    return pd.DataFrame(
        {
            "report_datetime": pd.Timestamp(report_datetime),
            "game_date": pd.to_datetime(frame["GameDate"], format="%m/%d/%Y"),
            "matchup": frame["Matchup"],
            "team": frame["Team"],
            "player": frame["player"],
            "status": frame["status"],
        },
        columns=COLUMNS,
    )


def parse_pdf(data: bytes, report_datetime: datetime) -> pd.DataFrame:
    import pdfplumber

    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return parse_words([page.extract_words() for page in pdf.pages], report_datetime)


def _slots(now: datetime) -> list[datetime]:
    """Horários de publicação (leste dos EUA, sem fuso) do mais recente até `MAX_SLOTS` meias horas atrás."""
    local = now.astimezone(EASTERN).replace(tzinfo=None, second=0, microsecond=0)
    latest = local.replace(minute=local.minute - local.minute % 30)
    return [latest - timedelta(minutes=30 * k) for k in range(MAX_SLOTS)]


def store_report(db_path: str | Path, frame: pd.DataFrame) -> None:
    from .live_store import connect_state

    rows = frame.assign(
        report_datetime=frame["report_datetime"].dt.strftime("%Y-%m-%dT%H:%M:%S"),
        game_date=frame["game_date"].dt.strftime("%Y-%m-%d"),
    )[COLUMNS]
    with connect_state(db_path) as connection:
        connection.executemany(
            "INSERT INTO official_injury_report VALUES (?,?,?,?,?,?)",
            rows.astype(object).where(rows.notna(), None).itertuples(index=False, name=None),
        )


def stored_versions(db_path: str | Path) -> set[str]:
    from .live_store import connect_state

    with connect_state(db_path) as connection:
        return {
            r[0] for r in connection.execute("SELECT DISTINCT report_datetime FROM official_injury_report")
        }


def fetch_latest(db_path: str | Path, now: datetime | None = None) -> str | None:
    """Garante no banco a última versão publicada até `now`; devolve o horário dela (ou None).

    Volta de meia em meia hora enquanto a versão não existe; para ao achar uma já guardada (não baixa de
    novo) ou na primeira falha de rede (sem martelar a fonte).
    """
    stored = stored_versions(db_path)
    for slot in _slots(now or utc_now()):
        key = slot.isoformat()
        if key in stored:
            return key
        try:
            reply = requests.get(report_url(slot), timeout=(5, 30))
        except requests.RequestException as error:
            record_source_result(db_path, SOURCE, type(error).__name__)
            return None
        if reply.status_code != 200 or not reply.content.startswith(b"%PDF"):
            continue  # versão não publicada nesse horário (404/403)
        try:
            frame = parse_pdf(reply.content, slot)
        except Exception as error:  # PDF corrompido ou layout novo: sem boletim, a rotina segue
            logger.warning("Boletim oficial de %s ilegível", key, exc_info=True)
            record_source_result(db_path, SOURCE, type(error).__name__)
            return None
        if frame.empty:
            record_source_result(db_path, SOURCE, "EmptyReport")
            return None
        store_report(db_path, frame)
        record_source_result(db_path, SOURCE)
        return key
    return None


def load_reports(db_path: str | Path) -> pd.DataFrame:
    """Todas as versões guardadas, no formato de `COLUMNS`."""
    from .live_store import connect_state, state_path

    if not state_path(db_path).exists():
        return pd.DataFrame(columns=COLUMNS).astype({"report_datetime": "datetime64[ns]"})
    with connect_state(db_path) as connection:
        frame = pd.read_sql_query("SELECT * FROM official_injury_report", connection)
    return frame.assign(
        report_datetime=pd.to_datetime(frame["report_datetime"]),
        game_date=pd.to_datetime(frame["game_date"]),
    )


def history_reports(parquet: pd.DataFrame) -> pd.DataFrame:
    """Arquivo do acervo (`nba_stats_injury_report`, `report_datetime` já no leste dos EUA) no formato
    de `COLUMNS`. Time sem boletim enviado vira status `NOT_SUBMITTED`."""
    status = parquet["current_status"].where(parquet["reason"].ne(NOT_SUBMITTED), NOT_SUBMITTED)
    return pd.DataFrame(
        {
            "report_datetime": pd.to_datetime(parquet["report_datetime"]).astype("datetime64[ns]"),
            "game_date": pd.to_datetime(parquet["game_date"]).astype("datetime64[ns]"),
            "matchup": parquet["report_matchup"],
            "team": parquet["team"].map(_team),
            "player": parquet["report_player_name"],
            "status": status,
        }
    )
