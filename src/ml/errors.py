"""Prediction Error Intelligence: vieses sistemáticos nas previsões fora da amostra.

Entrada: as previsões de teste do walk-forward (cada linha foi prevista por um modelo que nunca viu o
jogo). Para cada mercado e contexto, mede o viés (previsto − real) do modelo candidato, com intervalo de
confiança por bootstrap de jogos inteiros e correção de Benjamini–Hochberg pelos muitos testes.

Uma correção só é considerada útil se, estimada apenas com janelas anteriores, reduzir o erro na janela
seguinte. Correlação não é causa: as explicações são hipóteses.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .registry import cluster_bootstrap

MIN_ROWS = 300
MIN_GAMES = 50
MIN_EFFECT = 0.05  # viés do segmento, além do geral, de pelo menos 5% do MAE do mercado
ALPHA = 0.05


@dataclass(frozen=True)
class Segment:
    key: str
    label: str
    rule: Callable[[pd.DataFrame], pd.Series]
    explanation: str
    action: str
    pre_game: bool = True  # conhecido antes do jogo (pode virar correção)


def _quantile(column: str, q_low: float, q_high: float) -> tuple[Callable, Callable]:
    low = lambda f: f[column] <= f[column].quantile(q_low)  # noqa: E731
    high = lambda f: f[column] >= f[column].quantile(q_high)  # noqa: E731
    return low, high


_pace_low, _pace_high = _quantile("expected_pace", 0.2, 0.8)
_line_low, _line_high = _quantile("line", 0.2, 0.8)


def _opp(f: pd.DataFrame) -> pd.Series:
    column = next((c for c in f.columns if c.startswith("opp_allows_")), None)
    return f[column] if column else pd.Series(np.nan, index=f.index)


SEGMENTS = (
    Segment("b2b", "Segundo jogo em noites seguidas (back-to-back)", lambda f: f["b2b"].eq(1),
            "Cansaço e redistribuição de minutos em jogos consecutivos.",
            "Testar a variável de back-to-back com interação por idade/minutos."),
    Segment("away", "Jogos fora de casa", lambda f: f["home"].eq(0),
            "Diferença de ambiente e de rotação entre casa e fora.", "Testar interação mando × minutos."),
    Segment("home", "Jogos em casa", lambda f: f["home"].eq(1),
            "Diferença de ambiente e de rotação entre casa e fora.", "Testar interação mando × minutos."),
    Segment("returning", "Retorno após 3+ jogos ausente", lambda f: f["returning"].eq(1),
            "Restrição de minutos no retorno de lesão ou ausência.",
            "Reduzir minutos esperados nos primeiros jogos após ausência."),
    Segment("minutes_up", "Aumento recente de minutos (+4 min)", lambda f: f["minutes_trend"] >= 4,
            "Mudança de função ainda não absorvida pelas médias.", "Dar mais peso aos últimos 3 jogos."),
    Segment("minutes_down", "Queda recente de minutos (−4 min)", lambda f: f["minutes_trend"] <= -4,
            "Perda de espaço na rotação.", "Dar mais peso aos últimos 3 jogos."),
    Segment("low_minutes", "Poucos minutos recentes (< 20 min)", lambda f: f["minutes_5"] < 20,
            "Jogadores de rotação curta têm minutos voláteis.", "Modelar minutos separadamente da taxa."),
    Segment("guards", "Armadores", lambda f: f["pos_guard"].eq(1), "Perfil de posição.",
            "Testar modelos separados por posição."),
    Segment("centers", "Pivôs", lambda f: f["pos_center"].eq(1), "Perfil de posição.",
            "Testar modelos separados por posição."),
    Segment("strong_defense", "Defesa adversária forte (cede 5%+ abaixo da média)", lambda f: _opp(f) <= 0.95,
            "Ajuste defensivo possivelmente fraco ou excessivo.", "Rever o peso da defesa adversária."),
    Segment("weak_defense", "Defesa adversária fraca (cede 5%+ acima da média)", lambda f: _opp(f) >= 1.05,
            "Ajuste defensivo possivelmente fraco ou excessivo.", "Rever o peso da defesa adversária."),
    Segment("fast_pace", "Ritmo esperado alto (20% mais rápidos)", _pace_high,
            "Mais posses, mais oportunidades.", "Testar o ritmo esperado como multiplicador."),
    Segment("slow_pace", "Ritmo esperado baixo (20% mais lentos)", _pace_low,
            "Menos posses.", "Testar o ritmo esperado como multiplicador."),
    Segment("high_line", "Linhas altas (20% maiores)", _line_high,
            "Estrelas: regressão à média diferente.", "Calibrar por faixa de linha."),
    Segment("low_line", "Linhas baixas (20% menores)", _line_low,
            "Reservas: muitos zeros e pouca amostra.", "Calibrar por faixa de linha."),
    Segment("early_season", "Início de temporada (< 10 jogos)", lambda f: f["season_games"] < 10,
            "Pouca informação da temporada atual.", "Aumentar o peso da temporada anterior."),
    Segment("blowout", "Jogo decidido (margem final ≥ 15)", lambda f: f["margin"].abs() >= 15,
            "Titulares descansam no fim de jogos decididos.",
            "Usar a diferença de força entre os times como variável; a margem final só se sabe depois.",
            pre_game=False),
)  # fmt: skip


def benjamini_hochberg(p_values: np.ndarray) -> np.ndarray:
    order = np.argsort(p_values)
    ranked = p_values[order] * len(p_values) / (np.arange(len(p_values)) + 1)
    q = np.minimum.accumulate(ranked[::-1])[::-1]
    out = np.empty_like(q)
    out[order] = np.clip(q, 0, 1)
    return out


def _p_value(diff: np.ndarray, clusters: np.ndarray, draws: int = 2000, seed: int = 11) -> float:
    """Bilateral, por bootstrap de jogos: com que frequência o sinal da média inverte."""
    frame = pd.DataFrame({"d": diff, "c": clusters}).groupby("c")["d"].agg(["sum", "count"])
    sums, counts = frame["sum"].to_numpy(), frame["count"].to_numpy()
    picks = np.random.default_rng(seed).integers(0, len(sums), size=(draws, len(sums)))
    means = sums[picks].sum(axis=1) / counts[picks].sum(axis=1)
    share = min(np.mean(means <= 0), np.mean(means >= 0))
    return float(min(1.0, 2 * max(share, 1 / draws)))


def _correction_test(rows: pd.DataFrame, mask: pd.Series, column: str) -> dict:
    """Correção do viés do segmento estimada só com janelas anteriores e aplicada na seguinte."""
    folds = list(dict.fromkeys(rows["fold"]))
    before = after = 0.0
    n = wins = tested = 0
    for i, fold in enumerate(folds[1:], 1):
        past = rows.loc[rows["fold"].isin(folds[:i]) & mask]
        now = rows.loc[rows["fold"].eq(fold) & mask]
        if len(past) < MIN_ROWS or now.empty:
            continue
        shift = float((past[column] - past["actual"]).mean())
        old = np.abs(now[column] - now["actual"])
        new = np.abs(now[column] - shift - now["actual"])
        before, after, n = before + old.sum(), after + new.sum(), n + len(now)
        wins += int(new.mean() < old.mean())
        tested += 1
    if not tested:
        return {"status": "Amostra insuficiente para validar", "folds": 0}
    improvement = 1 - after / before
    validated = improvement > 0 and wins / tested >= 2 / 3
    return {
        "status": "Melhora fora da amostra" if validated else "Não melhora fora da amostra",
        "mae_change": float((after - before) / n),
        "relative_improvement": float(improvement),
        "folds": tested,
        "folds_improved": wins,
    }


def analyze(rows: pd.DataFrame, column: str = "pred_selected") -> dict:
    """Insights por mercado e segmento, erros por jogador e por adversário, e desempenho no tempo."""
    insights = []
    tested = []
    for market, data in rows.groupby("market"):
        data = data.reset_index(drop=True)
        residual = (data[column] - data["actual"]).to_numpy()
        overall_bias = float(residual.mean())
        mae = float(np.abs(residual).mean())
        for segment in SEGMENTS:
            mask = segment.rule(data).fillna(False).astype(bool)
            subset = data.loc[mask]
            games = subset["game_id"].nunique()
            entry = {
                "market": market,
                "segment": segment.key,
                "problem": segment.label,
                "n": int(len(subset)),
                "games": int(games),
            }
            if len(subset) < MIN_ROWS or games < MIN_GAMES:
                tested.append(entry | {"status": "Amostra insuficiente"})
                continue
            diff = residual[mask.to_numpy()] - overall_bias
            ci = cluster_bootstrap(diff, subset["game_id"].to_numpy())
            entry |= {
                "bias": float(residual[mask.to_numpy()].mean()),
                "overall_bias": overall_bias,
                "excess_bias": float(diff.mean()),
                "excess_bias_ci95": ci,
                "p_value": _p_value(diff, subset["game_id"].to_numpy()),
                "segment_mae": float(np.abs(residual[mask.to_numpy()]).mean()),
                "market_mae": mae,
                "explanation": segment.explanation + " (hipótese; correlação não implica causa)",
                "action": segment.action,
                "pre_game": segment.pre_game,
                "mask": mask,
            }
            tested.append(entry)
    measurable = [t for t in tested if "p_value" in t]
    if measurable:
        q = benjamini_hochberg(np.array([t["p_value"] for t in measurable]))
        for item, q_value in zip(measurable, q, strict=True):
            item["q_value"] = float(q_value)
            significant = q_value < ALPHA and abs(item["excess_bias"]) >= MIN_EFFECT * item["market_mae"]
            item["status"] = "Viés significativo" if significant else "Sem evidência de viés"
            if significant:
                direction = "superestima" if item["excess_bias"] > 0 else "subestima"
                data = rows.loc[rows["market"].eq(item["market"])].reset_index(drop=True)
                item["finding"] = (
                    f"O modelo {direction} {item['market'].upper()} em '{item['problem']}' em "
                    f"{abs(item['excess_bias']):.2f} além do viés geral "
                    f"({item['n']} previsões, {item['games']} jogos)."
                )
                item["impact"] = (
                    f"MAE no segmento {item['segment_mae']:.2f} contra {item['market_mae']:.2f} no mercado"
                )
                item["correction"] = (
                    _correction_test(data, item["mask"], column)
                    if item["pre_game"]
                    else {"status": "Não corrigível antes do jogo (informação pós-jogo)"}
                )
                insights.append({k: v for k, v in item.items() if k != "mask"})
    tested = [{k: v for k, v in t.items() if k != "mask"} for t in tested]
    return {
        "column": column,
        "insights": sorted(insights, key=lambda i: i["q_value"]),
        "segments": tested,
        "by_player": _by_group(rows, "player_name", column, minimum=40),
        "by_opponent": _by_group(rows, "opponent", column, minimum=200),
        "timeline": _timeline(rows, column),
        "drift": _drift(rows, column),
    }


def _by_group(rows: pd.DataFrame, key: str, column: str, minimum: int) -> list[dict]:
    frame = rows.assign(error=rows[column] - rows["actual"])
    grouped = frame.groupby(["market", key])["error"].agg(
        n="size", bias="mean", mae=lambda e: float(np.abs(e).mean())
    )
    grouped = grouped.loc[grouped["n"] >= minimum].reset_index()
    grouped = grouped.reindex(grouped["bias"].abs().sort_values(ascending=False).index)
    return grouped.head(30).to_dict("records")


def _timeline(rows: pd.DataFrame, column: str) -> list[dict]:
    """MAE mensal do candidato e do método atual (evolução dos erros)."""
    frame = rows.assign(month=pd.to_datetime(rows["game_date"]).dt.strftime("%Y-%m"))
    out = []
    for (market, month), data in frame.groupby(["market", "month"]):
        out.append({
            "market": market, "month": month, "n": int(len(data)),
            "mae_candidate": float(np.abs(data[column] - data["actual"]).mean()),
            "mae_current": float(np.abs(data["pred_metodo_atual"] - data["actual"]).mean()),
        })  # fmt: skip
    return out


def _drift(rows: pd.DataFrame, column: str) -> list[dict]:
    """Queda de desempenho: a vantagem sobre o método atual na última janela contra as anteriores."""
    out = []
    for market, data in rows.groupby("market"):
        gains = []
        for fold, part in data.groupby("fold", sort=False):
            current = np.abs(part["pred_metodo_atual"] - part["actual"]).mean()
            candidate = np.abs(part[column] - part["actual"]).mean()
            gains.append((fold, float(1 - candidate / current)))
        if len(gains) < 3:
            continue
        previous = float(np.mean([g for _, g in gains[:-1]]))
        last = gains[-1][1]
        out.append({
            "market": market, "last_fold": gains[-1][0], "last_gain": last, "previous_gain": previous,
            "degraded": previous > 0 and last < previous / 2,
        })  # fmt: skip
    return out
