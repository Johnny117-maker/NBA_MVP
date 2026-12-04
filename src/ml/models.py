"""Candidatos por mercado: referências simples, o método atual e modelos de aprendizado de máquina.

Pré-processamento (imputação e padronização) é ajustado só no treino, dentro do pipeline.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd
from scipy.optimize import nnls
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LinearRegression, PoissonRegressor, Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBRegressor

# Referências: não aprendem nada, servem de régua.
BENCHMARKS: dict[str, Callable[[pd.DataFrame, str], pd.Series]] = {
    "media_temporada": lambda f, s: f[f"{s}_season"].fillna(f[f"{s}_mean10"]),
    "media_recente": lambda f, s: f[f"{s}_mean10"],
    "minutos_x_taxa": lambda f, s: f[f"{s}_rate10"] * f["minutes_5"],
    "metodo_atual": lambda f, s: f[f"cur_{s}"],
}


def _linear(model: Any) -> Callable[[], Any]:
    return lambda: make_pipeline(SimpleImputer(strategy="median"), StandardScaler(), model)


LEARNERS: dict[str, Callable[[], Any]] = {
    "linear": _linear(LinearRegression()),
    "ridge": _linear(Ridge(alpha=10.0)),
    "poisson": _linear(PoissonRegressor(alpha=1e-4, max_iter=400)),
    "random_forest": lambda: make_pipeline(
        SimpleImputer(strategy="median"),
        RandomForestRegressor(
            n_estimators=60, max_depth=12, min_samples_leaf=50, max_samples=0.3, n_jobs=-1, random_state=7
        ),
    ),
    "gradient_boosting": lambda: HistGradientBoostingRegressor(
        loss="poisson",
        learning_rate=0.05,
        max_iter=300,
        max_leaf_nodes=31,
        min_samples_leaf=100,
        random_state=7,
    ),
    "xgboost": lambda: XGBRegressor(
        objective="count:poisson",
        n_estimators=400,
        learning_rate=0.05,
        max_depth=5,
        subsample=0.8,
        colsample_bytree=0.8,
        min_child_weight=20,
        n_jobs=-1,
        random_state=7,
    ),
}


def feature_columns(features: list[str], stat: str) -> list[str]:
    """Todas as variáveis gerais e o método atual do próprio mercado (pré-jogo)."""
    return [*features, f"cur_{stat}", f"ref_{stat}"]


def fit_predict(name: str, train: pd.DataFrame, others: list[pd.DataFrame], columns: list[str], stat: str):
    model = LEARNERS[name]()
    model.fit(train[columns], train[stat])
    return [np.clip(model.predict(frame[columns]), 0, None) for frame in others]


def ensemble_weights(predictions: np.ndarray, actual: np.ndarray) -> np.ndarray:
    """Pesos não negativos que minimizam o erro quadrático em validação (somam 1)."""
    weights, _ = nnls(predictions, actual)
    total = weights.sum()
    return weights / total if total > 0 else np.full(predictions.shape[1], 1 / predictions.shape[1])
