"""Múltiplas com correlação entre seleções.

A probabilidade conjunta usa uma cópula gaussiana: cada seleção vira um evento
"variável latente acima de um corte" com a probabilidade marginal do modelo, e as
latentes têm a correlação estimada do histórico. Seleções de jogos diferentes são
independentes; dentro do mesmo jogo, a correlação vem dos jogos passados em comum
e é encolhida em direção a zero quando há poucos jogos.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.stats import norm

SHRINK_GAMES = 15  # rho efetivo = rho × n / (n + 15)
MIN_COMMON_GAMES = 8
REDUNDANT_RHO = 0.7


@dataclass(frozen=True)
class Leg:
    id: str
    game_key: str
    probability: float
    odds: float | None
    kind: str  # "player" ou "game"
    market: str  # mercado de jogador (pts, pra...) ou "moneyline", "spread", "total", "team_total"
    side: str  # Over/Under para props, total e team_total; "win"/"cover" para moneyline e spread
    player_id: int | None = None
    team: str | None = None  # sigla do time da seleção (mercados de jogo)
    label: str = ""


def leg_series(leg: Leg, player_history: pd.DataFrame, team_games: pd.DataFrame) -> pd.Series:
    """Série histórica por game_id cujo valor alto favorece a seleção.

    `team_games`: uma linha por (game_id, team) com `pts` e `opp_pts` (ver `team_ratings.team_game_table`).
    """
    if leg.kind == "player":
        rows = player_history.loc[player_history["player_id"].eq(leg.player_id)]
        values = rows.set_index("game_id")[leg.market].astype(float)
        values = values - values.mean()
        return -values if leg.side == "Under" else values
    rows = team_games.loc[team_games["team"].eq(leg.team)].set_index("game_id")
    if leg.market in {"moneyline", "spread"}:
        return (rows["pts"] - rows["opp_pts"]).astype(float)
    if leg.market in {"total", "team_total"}:
        values = (rows["pts"] + rows["opp_pts"] if leg.market == "total" else rows["pts"]).astype(float)
        return -values if leg.side == "Under" else values
    raise ValueError(f"Mercado de jogo desconhecido: {leg.market}")


def _pair_correlation(a: pd.Series, b: pd.Series) -> tuple[float, int]:
    joined = pd.concat([a, b], axis=1, join="inner").dropna()
    n = len(joined)
    if n < MIN_COMMON_GAMES or joined.iloc[:, 0].std() == 0 or joined.iloc[:, 1].std() == 0:
        return 0.0, n
    rho = float(np.corrcoef(joined.iloc[:, 0], joined.iloc[:, 1])[0, 1])
    return rho * n / (n + SHRINK_GAMES), n


def _nearest_correlation(matrix: np.ndarray) -> np.ndarray:
    """Projeta para semidefinida positiva (autovalores ≥ 1e-6) e diagonal 1."""
    values, vectors = np.linalg.eigh((matrix + matrix.T) / 2)
    fixed = vectors @ np.diag(np.clip(values, 1e-6, None)) @ vectors.T
    scale = np.sqrt(np.diag(fixed))
    return fixed / np.outer(scale, scale)


def correlation_matrix(
    legs: list[Leg], player_history: pd.DataFrame, team_games: pd.DataFrame
) -> tuple[np.ndarray, list[dict]]:
    n = len(legs)
    matrix = np.eye(n)
    pairs = []
    series = [leg_series(leg, player_history, team_games) for leg in legs]
    for i in range(n):
        for j in range(i + 1, n):
            if legs[i].game_key != legs[j].game_key:
                continue  # jogos diferentes: independentes
            rho, common = _pair_correlation(series[i], series[j])
            rho = float(np.clip(rho, -0.95, 0.95))
            matrix[i, j] = matrix[j, i] = rho
            pairs.append({"a": legs[i].id, "b": legs[j].id, "rho": rho, "common_games": common})
    return _nearest_correlation(matrix), pairs


def joint_probability(
    probabilities: list[float], correlation: np.ndarray, samples: int = 200_000, seed: int = 7
) -> float:
    """P(todas as seleções acertam) pela cópula gaussiana, por Monte Carlo."""
    p = np.clip(np.asarray(probabilities, dtype=float), 1e-9, 1 - 1e-9)
    if np.allclose(correlation, np.eye(len(p))):
        return float(np.prod(p))
    thresholds = norm.ppf(1 - p)
    rng = np.random.default_rng(seed)
    latent = rng.multivariate_normal(np.zeros(len(p)), correlation, size=samples, method="cholesky")
    return float(np.mean(np.all(latent > thresholds, axis=1)))


def _redundancies(legs: list[Leg], pairs: list[dict]) -> list[str]:
    by_id = {leg.id: leg for leg in legs}
    notes = []
    for pair in pairs:
        a, b = by_id[pair["a"]], by_id[pair["b"]]
        same_player = a.player_id is not None and a.player_id == b.player_id
        if same_player and a.market == b.market:
            notes.append(f"{a.label} e {b.label}: mesmo jogador e mercado")
        elif abs(pair["rho"]) >= REDUNDANT_RHO:
            notes.append(f"{a.label} e {b.label}: correlação {pair['rho']:+.2f}, quase a mesma aposta")
    return notes


def analyze_parlay(
    legs: list[Leg],
    player_history: pd.DataFrame,
    team_games: pd.DataFrame,
    stake: float = 1.0,
) -> dict:
    if not 2 <= len(legs) <= 12:
        raise ValueError("Uma múltipla precisa de 2 a 12 seleções.")
    if stake <= 0 or not math.isfinite(stake):
        raise ValueError("Valor apostado inválido.")
    correlation, pairs = correlation_matrix(legs, player_history, team_games)
    probabilities = [leg.probability for leg in legs]
    independent = float(np.prod(probabilities))
    joint = joint_probability(probabilities, correlation)
    priced = all(leg.odds is not None for leg in legs)
    combined_odds = float(np.prod([leg.odds for leg in legs if leg.odds is not None])) if priced else None
    ev = joint * combined_odds - 1 if combined_odds is not None else None
    singles_ev = (
        float(np.mean([leg.probability * leg.odds - 1 for leg in legs if leg.odds is not None]))
        if priced
        else None
    )
    max_rho = max((abs(p["rho"]) for p in pairs), default=0.0)
    redundancies = _redundancies(legs, pairs)
    if joint < 0.10 or len(legs) >= 6 or redundancies:
        risk = "Alto"
    elif joint < 0.25 or max_rho >= 0.4 or len(legs) >= 4:
        risk = "Médio"
    else:
        risk = "Baixo"
    return {
        "legs": len(legs),
        "combined_odds": combined_odds,
        "independent_probability": independent,
        "joint_probability": joint,
        "correlation_effect": joint - independent,
        "expected_value": ev,
        "average_single_ev": singles_ev,
        "potential_return": stake * combined_odds if combined_odds is not None else None,
        "stake": stake,
        "risk": risk,
        "pairs": pairs,
        "redundancies": redundancies,
        "notes": ([] if priced else ["Há seleções sem odd real: odd combinada, retorno e EV indisponíveis."]),
    }
