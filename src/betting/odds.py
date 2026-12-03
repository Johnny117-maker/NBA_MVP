"""Matemática de odds decimais: probabilidade implícita, margem da casa, edge e EV."""

from __future__ import annotations

import math


def _check_odds(decimal_odds: float) -> float:
    value = float(decimal_odds)
    if not math.isfinite(value) or value <= 1.0:
        raise ValueError(f"Odd decimal inválida: {decimal_odds!r} (precisa ser maior que 1).")
    return value


def _check_probability(probability: float) -> float:
    value = float(probability)
    if not math.isfinite(value) or not 0.0 <= value <= 1.0:
        raise ValueError(f"Probabilidade inválida: {probability!r}.")
    return value


def implied_probability(decimal_odds: float) -> float:
    """1 / odd. Inclui a margem da casa, então os dois lados somam mais de 100%."""
    return 1.0 / _check_odds(decimal_odds)


def no_vig_probabilities(odds_side: float, odds_other: float) -> tuple[float, float]:
    """Probabilidades justas dos dois lados, retirando a margem proporcionalmente."""
    a, b = implied_probability(odds_side), implied_probability(odds_other)
    return a / (a + b), b / (a + b)


def bookmaker_margin(odds_side: float, odds_other: float) -> float:
    """Margem (overround) do mercado de dois lados: soma das implícitas − 1."""
    return implied_probability(odds_side) + implied_probability(odds_other) - 1.0


def edge(probability: float, decimal_odds: float) -> float:
    """Probabilidade estimada − probabilidade implícita, em fração (0,05 = 5 p.p.)."""
    return _check_probability(probability) - implied_probability(decimal_odds)


def expected_value(probability: float, decimal_odds: float, push_probability: float = 0.0) -> float:
    """Retorno esperado por unidade apostada.

    Sem devolução: p × odd − 1. Com linha inteira, o empate (push) devolve a aposta,
    então EV = p × (odd − 1) − (1 − p − p_push).
    """
    p = _check_probability(probability)
    push = _check_probability(push_probability)
    if p + push > 1.0 + 1e-9:
        raise ValueError("Probabilidade de acerto + empate maior que 1.")
    odds = _check_odds(decimal_odds)
    return p * (odds - 1.0) - (1.0 - p - push)
