"""Classificação das oportunidades e confiança estatística.

Princípios:
- A classificação parte do valor (EV e edge), nunca da probabilidade isolada.
- Sem odd real não há EV: o teto é "Sem vantagem estatística".
- Edge grande demais é tratado como suspeito (quase sempre dado ou modelo errado).
- Divergência grande do mercado (prob. sem margem) não vira oportunidade: o modelo só vê o
  box score, a casa vê escalação e minutos. Com Brier calibrado mal abaixo de uma constante,
  discordar do mercado em mais de alguns p.p. indica falta de informação, não valor.
- Confiança estatística mede a solidez da estimativa (amostra, variância, dados), não a chance de acerto.
- A classificação descreve valor, não é a indicação do dia: as indicações ("Maior chance") saem de
  `select_top_picks`, pela probabilidade de acerto, só acima do empate (decisões do dono, 2026-12-25 e 26).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

EXCELLENT = "Excelente oportunidade"
GOOD = "Boa oportunidade"
MODERATE = "Oportunidade moderada"
NO_EDGE = "Sem vantagem estatística"
AVOID = "Evitar aposta"
GRADES = (EXCELLENT, GOOD, MODERATE, NO_EDGE, AVOID)
GRADE_RANK = {grade: index for index, grade in enumerate(GRADES)}

SUSPICIOUS_EDGE = 0.15
MAX_MARKET_DIVERGENCE = 0.08
# Faixa de probabilidade do mercado em que o modelo de props foi validado: o backtest usa linhas
# perto da média do jogador (chance real ~40–57%). Linhas de cauda (odd ~2,5+) nunca foram testadas.
PROP_VALIDATED_RANGE = (0.35, 0.65)
# Acima disto o modelo de props é confiante demais nas linhas reais: em 2026-12 (n=187) disse 0,74
# e acertou 0,60 (audit/01_CALIBRACAO_LINHAS_REAIS.md). Limita a nota de valor e avisa no card; não tira
# das indicações (decisão do dono, 2026-12-26: em 7 dias com o motor, 52/66 sem o teto, 47/66 com ele).
MAX_PROP_PROBABILITY = 0.70
# Rótulos de `injuries.STATUS`. "Provável" (probable) também não é confirmação.
UNCONFIRMED_STATUSES = {"Questionável", "Improvável", "Dia a dia", "Provável", "Não classificado"}
# Em dúvida: fora das indicações do dia. "Provável" segue elegível, com o aviso de risco no card.
DOUBTFUL_STATUSES = UNCONFIRMED_STATUSES - {"Provável"}
OUT_STATUSES = {"Fora", "Suspenso", "Reserva por lesão"}
MIN_SEASON_GAMES = 5
# Em 9 dias reais, as 5–10 de maior chance por dia acertaram ~71–76%; as de maior EV, 34–41%.
MAX_TOP_PICKS = 10
# Palpites do mesmo jogo ganham e perdem juntos: em 25/12/2026, 5 das 10 indicações eram de um jogo só.
MAX_PICKS_PER_GAME = 3
MAX_QUOTE_AGE_MINUTES = 120
# Decisão do dono (2026-12-25): favoritos abaixo de 1,30 quase não pagam e tomariam as indicações.
MIN_TOP_PICK_ODDS = 1.30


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


UNDER_ABOVE_PROJECTION = "Under com a projeção acima da linha: a plataforma não indica este lado"
UNPROVEN_MARKET = (
    "Mercado em observação: o modelo ainda não foi conferido contra linhas reais, fora das indicações"
)


def under_against_projection(side: str, projection: float | None, line: float | None) -> bool:
    """Regra do dono: não indicar Under quando a projeção (média) fica acima da linha.

    Em contagens assimétricas o Under pode ter mais de 50% mesmo assim (média acima da mediana);
    a plataforma prefere não indicar a ir contra a própria projeção.
    """
    return side == "Under" and projection is not None and line is not None and projection > line


def hard_excluded(ctx: Context, side: str, projection: float | None, line: float | None) -> bool:
    """Regras que tiram um card das indicações qualquer que seja a chance (EV baixo não entra)."""
    return (
        ctx.injury_status in OUT_STATUSES | DOUBTFUL_STATUSES
        or (ctx.quote_age_minutes or 0) > MAX_QUOTE_AGE_MINUTES
        or ctx.season_games < MIN_SEASON_GAMES
        or under_against_projection(side, projection, line)
    )


def prop_excluded(ctx: Context, side: str, projection: float | None, line: float | None) -> bool:
    """Indicação de jogador exige também boletim válido."""
    return hard_excluded(ctx, side, projection, line) or not ctx.injury_bulletin_ok


def select_top_picks(cards: list[dict], limit: int = MAX_TOP_PICKS) -> list[dict]:
    """Indicações do dia: maior `hit_probability` entre os elegíveis em que ela passa do acerto que empata
    na odd (1/odd), uma por jogador e no máximo `MAX_PICKS_PER_GAME` por jogo. Pode dar menos de `limit`.

    Em mercados de jogo é uma por mercado, para não indicar os dois lados (ou duas linhas) dele.
    """
    eligible = (
        c
        for c in cards
        if c.get("top_pick_eligible")
        and (c.get("odds") or 0) >= MIN_TOP_PICK_ODDS
        and c["hit_probability"] * c["odds"] > 1
    )
    ranked = sorted(eligible, key=lambda c: -c["hit_probability"])
    picks: list[dict] = []
    seen: set[tuple] = set()
    per_game: Counter[str] = Counter()
    for card in ranked:
        game, player = card["game_key"], card.get("player_id")
        key = (game, card["market"] if player is None else player)
        if key not in seen and per_game[game] < MAX_PICKS_PER_GAME:
            seen.add(key)
            per_game[game] += 1
            picks.append(card)
        if len(picks) == limit:
            break
    return picks


def one_side_per_line(cards: list[dict]) -> list[dict]:
    """Todos os palpites do dia: por linha, só o lado de maior `hit_probability` (os dois lados juntos
    só perdem a margem). Spread ±linha é a mesma linha; jogador fora não entra, nem a linha cujo lado mais
    provável é um Under com a projeção acima dela."""
    best: dict[tuple, dict] = {}
    for card in cards:
        priced = card.get("odds") and card.get("hit_probability") is not None
        if not priced or card.get("injury_status") in OUT_STATUSES:
            continue
        line = card.get("line")
        if card.get("bet_type") == "game" and line is not None:
            line = abs(line)
        key = (card["game_key"], card.get("player_id"), card["market"], line)
        if key not in best or card["hit_probability"] > best[key]["hit_probability"]:
            best[key] = card
    return [
        c
        for c in best.values()
        if not under_against_projection(c["side"], c.get("projection"), c.get("line"))
    ]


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
    if ctx.quote_age_minutes is not None and ctx.quote_age_minutes > MAX_QUOTE_AGE_MINUTES:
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
    market_probability: float | None = None,
    validated_range: tuple[float, float] | None = None,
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
    if ctx.season_games < MIN_SEASON_GAMES:
        return Assessment(AVOID, confidence, risks, ["Amostra insuficiente para apostar"])
    if expected_value <= 0.02 or edge_value < 0.02:
        return Assessment(
            NO_EDGE, confidence, risks, ["EV ou edge pequenos demais para cobrir o erro do modelo"]
        )

    reasons.append(f"EV {expected_value:+.1%} e edge {edge_value * 100:+.1f} p.p.")
    if (
        validated_range is not None
        and market_probability is not None
        and not validated_range[0] <= market_probability <= validated_range[1]
    ):
        risks.append(
            f"Linha de cauda (mercado {market_probability:.0%}): fora da faixa em que o modelo foi "
            "validado, o EV calculado não é confiável"
        )
        return Assessment(NO_EDGE, confidence, risks, reasons)
    if validated_range is not None and probability > MAX_PROP_PROBABILITY:
        risks.append(
            f"Modelo em {probability:.0%}: acima de {MAX_PROP_PROBABILITY:.0%} ele erra para mais nas "
            "linhas reais, o EV calculado não é confiável"
        )
        return Assessment(NO_EDGE, confidence, risks, reasons)
    if market_probability is not None and probability - market_probability > MAX_MARKET_DIVERGENCE:
        gap = (probability - market_probability) * 100
        risks.append(
            f"Modelo {gap:.0f} p.p. acima do mercado sem margem: provável informação que o modelo "
            "não tem (minutos, escalação) ou linha alternativa"
        )
        return Assessment(NO_EDGE, confidence, risks, reasons)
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
