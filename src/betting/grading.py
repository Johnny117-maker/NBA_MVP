"""Classificação das oportunidades e confiança estatística.

Princípios:
- A classificação parte do valor (EV e edge), nunca da probabilidade isolada.
- Sem odd real não há EV: o teto é "Sem vantagem estatística".
- Edge grande demais é tratado como suspeito (quase sempre dado ou modelo errado).
- Confiança estatística mede a solidez da estimativa (amostra, variância, dados), não a chance de acerto.
"""

from __future__ import annotations

from dataclasses import dataclass, field

EXCELLENT = "Excelente oportunidade"
GOOD = "Boa oportunidade"
MODERATE = "Oportunidade moderada"
NO_EDGE = "Sem vantagem estatística"
AVOID = "Evitar aposta"
GRADES = (EXCELLENT, GOOD, MODERATE, NO_EDGE, AVOID)
GRADE_RANK = {grade: index for index, grade in enumerate(GRADES)}

SUSPICIOUS_EDGE = 0.15
# Rótulos de `injuries.STATUS`. "Provável" (probable) também não é confirmação.
UNCONFIRMED_STATUSES = {"Questionável", "Improvável", "Dia a dia", "Provável", "Não classificado"}
OUT_STATUSES = {"Fora", "Suspenso", "Reserva por lesão"}


@dataclass
class Context:
    season_games: int
    history_games: int
    coefficient_of_variation: float  # desvio / média da distribuição projetada
    injury_status: str | None = None  # status do boletim; None = sem registro
    injury_bulletin_ok: bool = True  # boletim recente recebido
    quote_age_minutes: float | None = None
    line_moved: bool = False
    back_to_back: bool = False


@dataclass
class Assessment:
    grade: str
    confidence: str
    risks: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)


def statistical_confidence(ctx: Context) -> str:
    """Alta / Média / Baixa pela solidez da estimativa (não é probabilidade de acerto)."""
    if ctx.season_games < 5 or ctx.coefficient_of_variation > 0.9 or not ctx.injury_bulletin_ok:
        return "Baixa"
    if ctx.season_games >= 15 and ctx.history_games >= 25 and ctx.coefficient_of_variation <= 0.5:
        return "Alta"
    return "Média"


def _risks(ctx: Context) -> list[str]:
    risks = []
    if ctx.injury_status in OUT_STATUSES:
        risks.append(f"Jogador listado como {ctx.injury_status}")
    elif ctx.injury_status in UNCONFIRMED_STATUSES:
        risks.append(f"Participação não confirmada ({ctx.injury_status})")
    if not ctx.injury_bulletin_ok:
        risks.append("Boletim de lesões indisponível ou desatualizado")
    if ctx.season_games < 5:
        risks.append(f"Amostra curta: {ctx.season_games} jogos na temporada")
    if ctx.coefficient_of_variation > 0.6:
        risks.append("Alta variância do mercado para este jogador")
    if ctx.quote_age_minutes is not None and ctx.quote_age_minutes > 120:
        risks.append(f"Odd consultada há {ctx.quote_age_minutes / 60:.0f} h")
    if ctx.line_moved:
        risks.append("Linha ou odd mudou desde a primeira consulta")
    if ctx.back_to_back:
        risks.append("Jogo em sequência (back-to-back)")
    return risks


def assess(
    probability: float,
    expected_value: float | None,
    edge_value: float | None,
    ctx: Context,
) -> Assessment:
    risks = _risks(ctx)
    confidence = statistical_confidence(ctx)
    reasons: list[str] = []

    if ctx.injury_status in OUT_STATUSES:
        return Assessment(AVOID, confidence, risks, ["Jogador fora da partida"])
    if expected_value is None or edge_value is None:
        reasons.append("Sem odd real: EV não calculável")
        return Assessment(NO_EDGE, confidence, risks, reasons)
    if expected_value < -0.02:
        return Assessment(AVOID, confidence, risks, [f"EV negativo ({expected_value:+.1%})"])
    if ctx.season_games < 5:
        return Assessment(AVOID, confidence, risks, ["Amostra insuficiente para apostar"])
    if expected_value <= 0.02 or edge_value < 0.02:
        return Assessment(
            NO_EDGE, confidence, risks, ["EV ou edge pequenos demais para cobrir o erro do modelo"]
        )

    reasons.append(f"EV {expected_value:+.1%} e edge {edge_value * 100:+.1f} p.p.")
    if edge_value > SUSPICIOUS_EDGE:
        risks.append("Edge acima de 15 p.p.: provável erro de dado ou de modelo, conferir")
        return Assessment(MODERATE, confidence, risks, reasons)

    blocking = (
        ctx.injury_status in UNCONFIRMED_STATUSES
        or not ctx.injury_bulletin_ok
        or ctx.line_moved
        or confidence == "Baixa"
    )
    if expected_value >= 0.08 and edge_value >= 0.06 and confidence == "Alta" and not blocking:
        grade = EXCELLENT
    elif expected_value >= 0.05 and edge_value >= 0.04 and ctx.season_games >= 10 and not blocking:
        grade = GOOD
    else:
        grade = MODERATE
    if blocking and grade == MODERATE and expected_value >= 0.05:
        reasons.append("Rebaixada por risco de contexto")
    return Assessment(grade, confidence, risks, reasons)
