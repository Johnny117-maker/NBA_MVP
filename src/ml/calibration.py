"""Distribuições de contagem, probabilidades de over/under e calibração (Platt, isotônica, ECE)."""

from __future__ import annotations

import numpy as np
from scipy.stats import nbinom, norm, poisson
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression

DISTRIBUTIONS = ("poisson", "negbin", "normal")
_SHAPES = np.array([1.0, 1.5, 2, 3, 4, 6, 8, 12, 16, 25, 40, 60, 100])


def _nb(mean: np.ndarray, shape: np.ndarray | float):
    mean = np.maximum(mean, 1e-6)
    return nbinom(shape, shape / (shape + mean))


def fit_distribution(kind: str, mean: np.ndarray, actual: np.ndarray) -> dict:
    """Parâmetro de dispersão ajustado em dados de validação (nunca no teste)."""
    if kind == "poisson":
        return {"kind": kind}
    if kind == "negbin":
        scores = [np.mean(_nb(mean, k).logpmf(actual)) for k in _SHAPES]
        return {"kind": kind, "shape": float(_SHAPES[int(np.argmax(scores))])}
    # Normal com desvio proporcional à raiz da média (a variância de contagens cresce com a média).
    scale = float(np.sqrt(np.mean((actual - mean) ** 2 / np.maximum(mean, 0.5))))
    return {"kind": kind, "scale": scale}


def log_score(params: dict, mean: np.ndarray, actual: np.ndarray) -> float:
    """Log-verossimilhança média do valor exato observado (maior é melhor)."""
    mean = np.maximum(mean, 1e-6)
    if params["kind"] == "poisson":
        p = poisson(mean).pmf(actual)
    elif params["kind"] == "negbin":
        p = _nb(mean, params["shape"]).pmf(actual)
    else:
        sd = params["scale"] * np.sqrt(np.maximum(mean, 0.5))
        p = norm.cdf(actual + 0.5, mean, sd) - norm.cdf(actual - 0.5, mean, sd)
    return float(np.mean(np.log(np.clip(p, 1e-12, 1))))


def choose_distribution(mean: np.ndarray, actual: np.ndarray) -> dict:
    """Escolhe a distribuição pela log-verossimilhança em validação; devolve a escolhida e os escores."""
    fitted = {kind: fit_distribution(kind, mean, actual) for kind in DISTRIBUTIONS}
    scores = {kind: log_score(params, mean, actual) for kind, params in fitted.items()}
    best = max(scores, key=lambda k: scores[k])
    return {**fitted[best], "scores": scores}


def over_probability(params: dict, mean: np.ndarray, line: np.ndarray) -> np.ndarray:
    """P(X > linha) para linhas de meio ponto."""
    mean = np.maximum(mean, 1e-6)
    threshold = np.floor(line)
    if params["kind"] == "poisson":
        return poisson(mean).sf(threshold)
    if params["kind"] == "negbin":
        shape = params["player_shape"] if "player_shape" in params else params["shape"]
        return _nb(mean, shape).sf(threshold)
    sd = params["scale"] * np.sqrt(np.maximum(mean, 0.5))
    return norm.sf(threshold + 0.5, mean, sd)


def _logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


class Calibrator:
    """Platt (logística sobre o logit) ou isotônica; `identity` não altera."""

    def __init__(self, method: str):
        self.method = method
        self.model: LogisticRegression | IsotonicRegression | None = None

    def fit(self, p: np.ndarray, y: np.ndarray) -> Calibrator:
        if self.method == "platt":
            self.model = LogisticRegression(C=1e6).fit(_logit(p).reshape(-1, 1), y)
        elif self.method == "isotonic":
            self.model = IsotonicRegression(out_of_bounds="clip", y_min=0.001, y_max=0.999).fit(p, y)
        return self

    def predict(self, p: np.ndarray) -> np.ndarray:
        if isinstance(self.model, LogisticRegression):
            return self.model.predict_proba(_logit(p).reshape(-1, 1))[:, 1]
        if isinstance(self.model, IsotonicRegression):
            return self.model.predict(p)
        return np.asarray(p)


def choose_calibrator(p: np.ndarray, y: np.ndarray) -> tuple[Calibrator, dict]:
    """Nenhuma, Platt ou isotônica: ajusta na 1ª metade da validação, compara na 2ª, refaz em tudo."""
    half = len(p) // 2
    scores = {}
    for method in ("identity", "platt", "isotonic"):
        fitted = Calibrator(method).fit(p[:half], y[:half])
        scores[method] = log_loss(fitted.predict(p[half:]), y[half:])
    best = min(scores, key=lambda m: scores[m])
    return Calibrator(best).fit(p, y), scores


def brier(p: np.ndarray, y: np.ndarray) -> float:
    return float(np.mean((p - y) ** 2))


def log_loss(p: np.ndarray, y: np.ndarray) -> float:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def reliability(p: np.ndarray, y: np.ndarray, bins: int = 10) -> list[dict]:
    edges = np.linspace(0, 1, bins + 1)
    index = np.clip(np.digitize(p, edges[1:-1]), 0, bins - 1)
    return [
        {
            "bin_low": float(edges[b]),
            "bin_high": float(edges[b + 1]),
            "predicted": float(p[index == b].mean()),
            "observed": float(y[index == b].mean()),
            "n": int((index == b).sum()),
        }
        for b in range(bins)
        if (index == b).any()
    ]


def expected_calibration_error(p: np.ndarray, y: np.ndarray, bins: int = 10) -> float:
    """Média ponderada de |prevista − observada| por faixa."""
    return float(sum(r["n"] * abs(r["predicted"] - r["observed"]) for r in reliability(p, y, bins)) / len(p))
