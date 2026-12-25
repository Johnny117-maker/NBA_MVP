"""Modelos Pydantic das entradas e das saídas estáveis da API."""

from __future__ import annotations

import math
from typing import Any, Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field


def clean(value: Any) -> Any:
    """JSON seguro: NaN/inf viram null, tipos do NumPy/pandas viram nativos."""
    if isinstance(value, dict):
        return {str(k): clean(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [clean(v) for v in value]
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    return value


class Card(BaseModel):
    """Um palpite: odd real ("priced") ou leitura estatística sem odd ("reading")."""

    model_config = ConfigDict(extra="allow")

    id: str
    type: Literal["priced", "reading"]
    bet_type: Literal["player", "game"]
    game_key: str
    matchup: str
    tipoff: str | None
    selection: str
    team: str | None
    market: str
    market_label: str
    side: str
    line: float | None
    line_source: str
    odds: float | None
    bookmaker: str | None
    projection: float | None
    probability: float
    implied_probability: float | None
    edge: float | None
    expected_value: float | None
    grade: str
    confidence: str
    risks: list[str]
    reasons: list[str]


class BetIn(BaseModel):
    card_id: str
    kind: Literal["simulado", "nao_apostado", "apostado"]
    stake: float = Field(gt=0, le=1_000_000)
    odds: float | None = Field(
        default=None, gt=1, description="Odd realmente obtida; obrigatória em 'apostado' sem odd no card."
    )
    bookmaker: str | None = None
    repeat: bool = Field(default=False, description="Confirma um segundo registro do mesmo palpite.")


class BetPatch(BaseModel):
    closing_odds: float | None = Field(default=None, gt=1)
    kind: Literal["simulado", "nao_apostado", "apostado"] | None = None


class ParlayIn(BaseModel):
    card_ids: list[str] = Field(min_length=2, max_length=12)
    stake: float = Field(default=10.0, gt=0, le=1_000_000)
    max_legs: int = Field(default=12, ge=2, le=12)


class ParlayOut(BaseModel):
    legs: int
    combined_odds: float | None
    independent_probability: float
    joint_probability: float
    correlation_effect: float
    expected_value: float | None
    average_single_ev: float | None
    potential_return: float | None
    stake: float
    risk: Literal["Baixo", "Médio", "Alto"]
    pairs: list[dict]
    redundancies: list[str]
    notes: list[str]
    selections: list[Card]
