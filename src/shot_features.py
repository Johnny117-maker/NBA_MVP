from __future__ import annotations

import numpy as np
import pandas as pd

from .nba_teams import TEAM_ABBREVIATION_TO_NAME

# Tradução dos SHOT_ZONE_BASIC da nba_api (seção 3.4 do planejamento).
ZONE_LABELS_PT: dict[str, str] = {
    "Restricted Area": "Aro",
    "In The Paint (Non-RA)": "Garrafão",
    "Mid-Range": "Meia distância",
    "Left Corner 3": "Canto esquerdo de três",
    "Right Corner 3": "Canto direito de três",
    "Above the Break 3": "Três frontal",
    "Backcourt": "Arremesso muito longo",
}

THREE_POINT_ZONES = {"Left Corner 3", "Right Corner 3", "Above the Break 3", "Backcourt"}
MIDRANGE_ZONES = {"Mid-Range"}

# Lista canônica e ordenada das zonas — mesma ordem de `ZONE_LABELS_PT`,
# reaproveitada por `src/shot_model/` para nomear colunas de feature por zona.
ZONES = list(ZONE_LABELS_PT)

_ZONE_SUMMARY_COLUMNS = [
    "shot_zone_basic",
    "zone_label",
    "attempts",
    "makes",
    "points",
    "avg_distance",
    "fg_pct",
    "frequency",
    "points_per_shot",
]

# Peso do "prior" (média da liga) na suavização bayesiana do FG% por zona —
# quanto maior, mais uma amostra pequena puxa para a média da liga em vez do
# valor observado (seção 6 do planejamento: 3 de 4 não é 75% de verdade).
SHRINKAGE_PRIOR_ATTEMPTS = 20

# Mínimo de tentativas para uma zona concorrer a "mais eficiente"/"maior diferença" —
# evita eleger uma zona de 1 arremesso convertido como destaque.
MIN_ATTEMPTS_FOR_RANKING = 5


def add_shot_value(shots: pd.DataFrame) -> pd.DataFrame:
    """Adiciona `shot_value` (2 ou 3 pontos) a partir de `shot_type`."""
    data = shots.copy()
    data["shot_value"] = np.where(data["shot_type"].str.startswith("3PT"), 3, 2)
    return data


# Vale o primeiro que combinar: "Turnaround Hook Shot" é gancho, não giro.
SHOT_KINDS = (
    ("Enterrada", "dunk"),
    ("Bandeja", "layup"),
    ("Floater ou gancho", "hook|float"),
    ("Step back", "step back"),
    ("Pull-up", "pull-?up"),
    ("Giro ou fadeaway", "fade|turnaround"),
    ("Em movimento", "running|driving"),
    ("Jump shot", "jump"),
)


def shot_types(
    shots: pd.DataFrame, league: pd.DataFrame, threes: bool = False
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Arremessos com `kind` e `points` (só os de 3, com `threes`) e o acerto por tipo contra a liga.

    `league`: tentativas e acertos por `action_type` e `shot_type` (`read_shot_type_totals`).
    """

    def label(data: pd.DataFrame) -> pd.DataFrame:
        kinds = [data["action_type"].str.contains(p, case=False) for _, p in SHOT_KINDS]
        data = add_shot_value(data).rename(columns={"shot_value": "points"})
        data["kind"] = np.select(kinds, [name for name, _ in SHOT_KINDS], default="Outro")
        return data.loc[data["points"].eq(3)] if threes else data

    keys = ["kind", "points"]
    shots, totals = label(shots), label(league).groupby(keys)[["attempts", "makes"]].sum()
    league_pct = (totals["makes"] / totals["attempts"]).rename("league_fg_pct")
    types = shots.groupby(keys)["shot_made"].agg(attempts="size", makes="sum").join(league_pct)
    return shots, types.sort_values("attempts", ascending=False).reset_index()


def zone_summary(shots: pd.DataFrame) -> pd.DataFrame:
    """Agrupa arremessos por zona: volume, eficiência e pontos por tentativa.

    Frequência (volume) e FG%/pontos por tentativa (eficiência) ficam em
    colunas separadas — seção 4 do planejamento pede que as duas nunca sejam
    misturadas numa taxa só, para não confundir "atira muito daqui" com
    "converte bem daqui".
    """
    if shots.empty:
        return pd.DataFrame(columns=_ZONE_SUMMARY_COLUMNS)

    data = add_shot_value(shots)
    made = data["shot_made"].astype(bool)
    data["points"] = np.where(made, data["shot_value"], 0)

    total_attempts = len(data)
    grouped = data.groupby("shot_zone_basic", as_index=False).agg(
        attempts=("shot_attempted", "size"),
        makes=("shot_made", "sum"),
        points=("points", "sum"),
        avg_distance=("shot_distance", "mean"),
    )
    grouped["makes"] = grouped["makes"].astype(int)
    grouped["fg_pct"] = grouped["makes"] / grouped["attempts"]
    grouped["frequency"] = grouped["attempts"] / total_attempts
    grouped["points_per_shot"] = grouped["points"] / grouped["attempts"]
    grouped["zone_label"] = grouped["shot_zone_basic"].map(ZONE_LABELS_PT).fillna(
        grouped["shot_zone_basic"]
    )

    return grouped[_ZONE_SUMMARY_COLUMNS].sort_values("attempts", ascending=False).reset_index(
        drop=True
    )


def league_zone_rates(shots: pd.DataFrame) -> pd.DataFrame:
    """FG% e pontos/tentativa por zona numa base de referência.

    `shots` deve ser a amostra usada como "liga" (ex.: todos os arremessos já
    coletados, ou uma temporada inteira) — quem chama decide o que conta como
    referência.
    """
    summary = zone_summary(shots)
    return summary[["shot_zone_basic", "fg_pct", "points_per_shot"]].rename(
        columns={"fg_pct": "league_fg_pct", "points_per_shot": "league_points_per_shot"}
    )


def compare_to_league(player_summary: pd.DataFrame, league_rates: pd.DataFrame) -> pd.DataFrame:
    """Cruza o resumo por zona de um jogador com a referência da liga.

    Adiciona `shrunk_fg_pct`: suavização bayesiana simples que puxa o FG%
    observado em direção à média da liga na proporção inversa do volume de
    tentativas (`SHRINKAGE_PRIOR_ATTEMPTS`) — protege contra amostra pequena
    (seção 6 do planejamento) sem esconder o valor bruto (`fg_pct` continua
    disponível ao lado).
    """
    merged = player_summary.merge(
        league_rates, on="shot_zone_basic", how="left", suffixes=("", "_league")
    )
    # Zona sem nenhuma referência de liga (ex.: liga vazia): não suaviza, mantém o valor observado.
    merged["league_fg_pct"] = merged["league_fg_pct"].fillna(merged["fg_pct"])
    merged["league_points_per_shot"] = merged["league_points_per_shot"].fillna(
        merged["points_per_shot"]
    )

    k = SHRINKAGE_PRIOR_ATTEMPTS
    merged["shrunk_fg_pct"] = (merged["makes"] + merged["league_fg_pct"] * k) / (
        merged["attempts"] + k
    )
    merged["diff_fg_pct"] = merged["fg_pct"] - merged["league_fg_pct"]
    merged["diff_points_per_shot"] = merged["points_per_shot"] - merged["league_points_per_shot"]
    return merged


def filter_shots(
    shots: pd.DataFrame,
    season: str | None = None,
    team_name: str | None = None,
    opponent: str | None = None,
    date_from: pd.Timestamp | str | None = None,
    date_to: pd.Timestamp | str | None = None,
    period: int | None = None,
    shot_zone_basic: str | None = None,
    made_only: bool | None = None,
    first_n_games: int | None = None,
    last_n_games: int | None = None,
) -> pd.DataFrame:
    """Aplica os segmentadores mais comuns (seções 7 e 13 do planejamento).

    Filtros simples sobre colunas que já existem em `player_shots` — mesmo
    espírito dos filtros de período/adversário já usados na página de
    jogadores (`pages/1_Jogadores.py`), sem precisar de nenhuma coleta nova.
    `first_n_games`/`last_n_games` habilitam a comparação "primeiros N ×
    últimos N jogos" da seção 7. Casa/fora, passagem por time e temporada
    regular/playoffs ainda não são suportados aqui: `player_shots` não guarda
    mando de quadra nem tipo de temporada nesta primeira versão.
    """
    data = shots
    if season is not None:
        data = data[data["season"] == season]
    if team_name is not None:
        data = data[data["team_name"] == team_name]
    if opponent is not None:
        data = data[data["opponent"] == opponent]
    if date_from is not None:
        data = data[data["game_date"] >= pd.Timestamp(date_from)]
    if date_to is not None:
        data = data[data["game_date"] <= pd.Timestamp(date_to)]
    if period is not None:
        data = data[data["period"] == period]
    if shot_zone_basic is not None:
        data = data[data["shot_zone_basic"] == shot_zone_basic]
    if made_only is not None:
        data = data[data["shot_made"].astype(bool) == made_only]
    if first_n_games is not None:
        earliest_games = (
            data[["game_id", "game_date"]]
            .drop_duplicates()
            .sort_values("game_date")
            .head(first_n_games)["game_id"]
        )
        data = data[data["game_id"].isin(earliest_games)]
    if last_n_games is not None:
        recent_games = (
            data[["game_id", "game_date"]]
            .drop_duplicates()
            .sort_values("game_date")
            .tail(last_n_games)["game_id"]
        )
        data = data[data["game_id"].isin(recent_games)]
    return data.reset_index(drop=True)


def shot_indicators(
    shots: pd.DataFrame, league_rates: pd.DataFrame | None = None
) -> dict[str, object]:
    """Indicadores gerais de um recorte de arremessos (seção 14 do planejamento)."""
    if shots.empty:
        return {}

    data = add_shot_value(shots)
    made = data["shot_made"].astype(bool)
    total_attempts = len(data)
    total_makes = int(made.sum())
    three_makes = int((made & (data["shot_value"] == 3)).sum())
    total_points = int((made * data["shot_value"]).sum())

    summary = zone_summary(shots)
    qualified = summary[summary["attempts"] >= MIN_ATTEMPTS_FOR_RANKING]

    indicators: dict[str, object] = {
        "total_attempts": total_attempts,
        "total_makes": total_makes,
        "fg_pct": total_makes / total_attempts,
        "efg_pct": (total_makes + 0.5 * three_makes) / total_attempts,
        "points_per_shot": total_points / total_attempts,
        "avg_distance": float(data["shot_distance"].mean()),
        "pct_rim": float(
            summary.loc[summary["shot_zone_basic"] == "Restricted Area", "frequency"].sum()
        ),
        "pct_three": float(
            summary.loc[summary["shot_zone_basic"].isin(THREE_POINT_ZONES), "frequency"].sum()
        ),
        "pct_midrange": float(
            summary.loc[summary["shot_zone_basic"].isin(MIDRANGE_ZONES), "frequency"].sum()
        ),
        "most_used_zone": summary.iloc[0]["zone_label"],
        "most_efficient_zone": (
            qualified.sort_values("points_per_shot", ascending=False).iloc[0]["zone_label"]
            if not qualified.empty
            else None
        ),
        "best_diff_zone": None,
        "best_diff_points_per_shot": None,
        "volume_low_efficiency_zone": None,
    }

    if league_rates is not None:
        compared = compare_to_league(summary, league_rates)
        compared_qualified = compared[compared["attempts"] >= MIN_ATTEMPTS_FOR_RANKING]
        if not compared_qualified.empty:
            best_diff = compared_qualified.sort_values(
                "diff_points_per_shot", ascending=False
            ).iloc[0]
            indicators["best_diff_zone"] = best_diff["zone_label"]
            indicators["best_diff_points_per_shot"] = float(best_diff["diff_points_per_shot"])

            volume_threshold = compared_qualified["attempts"].median()
            low_efficiency = compared_qualified[
                (compared_qualified["attempts"] >= volume_threshold)
                & (compared_qualified["diff_points_per_shot"] < 0)
            ].sort_values("attempts", ascending=False)
            if not low_efficiency.empty:
                indicators["volume_low_efficiency_zone"] = low_efficiency.iloc[0]["zone_label"]

    return indicators


def compare_periods(shots_a: pd.DataFrame, shots_b: pd.DataFrame) -> pd.DataFrame:
    """Tabela comparativa por zona entre dois recortes (seção 7 do planejamento).

    `shots_a`/`shots_b` já devem vir filtrados (ex.: por `filter_shots`) para o
    que se quer comparar — temporada anterior × atual, time anterior × atual,
    primeiros N jogos × últimos N, etc. Uma linha por zona presente em pelo
    menos um dos dois lados; zona ausente de um lado entra com volume zero.
    """
    summary_a = zone_summary(shots_a).set_index("shot_zone_basic")
    summary_b = zone_summary(shots_b).set_index("shot_zone_basic")
    zones = sorted(set(summary_a.index) | set(summary_b.index))

    rows = []
    for zone in zones:
        row_a = summary_a.loc[zone] if zone in summary_a.index else None
        row_b = summary_b.loc[zone] if zone in summary_b.index else None
        rows.append(
            {
                "shot_zone_basic": zone,
                "zone_label": ZONE_LABELS_PT.get(zone, zone),
                "attempts_a": int(row_a["attempts"]) if row_a is not None else 0,
                "attempts_b": int(row_b["attempts"]) if row_b is not None else 0,
                "frequency_a": float(row_a["frequency"]) if row_a is not None else 0.0,
                "frequency_b": float(row_b["frequency"]) if row_b is not None else 0.0,
                "fg_pct_a": float(row_a["fg_pct"]) if row_a is not None else np.nan,
                "fg_pct_b": float(row_b["fg_pct"]) if row_b is not None else np.nan,
                "points_per_shot_a": float(row_a["points_per_shot"]) if row_a is not None else np.nan,
                "points_per_shot_b": float(row_b["points_per_shot"]) if row_b is not None else np.nan,
            }
        )
    return pd.DataFrame(rows).sort_values(
        ["attempts_a", "attempts_b"], ascending=False
    ).reset_index(drop=True)


_OPPONENT_DEFENSE_COLUMNS = [
    "defending_team",
    "shot_zone_basic",
    "zone_label",
    "attempts_against",
    "makes_against",
    "points_against",
    "fg_pct_against",
]


def opponent_zone_defense(shots: pd.DataFrame) -> pd.DataFrame:
    """Tentativas, pontos e FG% permitidos por zona, por time defensor (seção 9).

    Deriva de `player_shots.opponent` (quem defendeu cada arremesso) — vira
    uma visão calculada em vez de uma tabela nova no banco (o
    `opponent_zone_defense` da seção 11 do planejamento). A amostra é limitada
    aos jogadores já coletados nesta base, não a liga inteira: quanto mais
    jogadores forem coletados, mais confiável fica o perfil defensivo de cada
    time.
    """
    if shots.empty:
        return pd.DataFrame(columns=_OPPONENT_DEFENSE_COLUMNS)

    data = add_shot_value(shots)
    made = data["shot_made"].astype(bool)
    data["points"] = np.where(made, data["shot_value"], 0)

    grouped = data.groupby(["opponent", "shot_zone_basic"], as_index=False).agg(
        attempts_against=("shot_attempted", "size"),
        makes_against=("shot_made", "sum"),
        points_against=("points", "sum"),
    )
    grouped["makes_against"] = grouped["makes_against"].astype(int)
    grouped["fg_pct_against"] = grouped["makes_against"] / grouped["attempts_against"]
    grouped["zone_label"] = grouped["shot_zone_basic"].map(ZONE_LABELS_PT).fillna(
        grouped["shot_zone_basic"]
    )
    grouped = grouped.rename(columns={"opponent": "defending_team"})
    return grouped[_OPPONENT_DEFENSE_COLUMNS]


# Jogos de "prior" ao comparar a defesa com a liga: com ~30 jogos por time, metades aleatórias da temporada
# 2026-27 dão confiabilidade média de ~0,57 para pontos cedidos por jogo na zona, o que equivale a ~20 jogos.
DEFENSE_PRIOR_GAMES = 20
MIN_DEFENSE_ATTEMPTS = 30  # tentativas cedidas; abaixo disso a defesa fica sem posição e sem efeito


def _shrunk_index(per_game: pd.Series, league: pd.Series | float, games: pd.Series) -> pd.Series:
    """Quanto a defesa foge da liga (0,10 = +10%), encolhido pela amostra."""
    return (per_game / league - 1) * games / (games + DEFENSE_PRIOR_GAMES)


def add_points_allowed_per_game(defense: pd.DataFrame, shots: pd.DataFrame) -> pd.DataFrame:
    """Pontos cedidos por jogo em cada zona e quanto isso foge da liga (`defense_index`: 0,10 = +10%).

    Por jogo, e não por arremesso: medido em 2026-12-25, pontos por arremesso não se repete entre metades
    da temporada nos cantos e na meia distância e não previu os jogos seguintes (inclinação 0,01); pontos
    por jogo previu (0,81; IC 95% 0,38 a 1,26; 4.073 atuações). O índice já vem encolhido pela amostra.
    """
    games = shots.groupby("opponent")["game_id"].nunique()
    data = defense.copy()
    team_games = data["defending_team"].map(games)
    data["points_per_game_against"] = data["points_against"] / team_games
    league = data.groupby("shot_zone_basic")["points_against"].transform("sum") / games.sum()
    data["league_points_per_game_against"] = league
    data["defense_index"] = _shrunk_index(
        data["points_per_game_against"], league.where(league > 0), team_games
    )
    return data


def free_throws_allowed_per_game(history: pd.DataFrame) -> pd.DataFrame:
    """Lances livres convertidos que cada defesa (índice: sigla) cede por jogo, no formato das zonas.

    Mesmo peso da amostra das zonas: medido em 2026-12-25, a confiabilidade na temporada é 0,67 e o efeito
    previu os jogos seguintes (inclinação 0,93; IC 95% 0,32 a 1,52). Somado ao das zonas, contra os pontos
    reais: 0,83 (0,36 a 1,29) em 4.834 atuações.
    """
    data = history.groupby("opponent").agg(
        points_against=("ftm", "sum"), attempts_against=("fta", "sum"), games=("game_id", "nunique")
    )
    league = data["points_against"].sum() / max(data["games"].sum(), 1)
    data["points_per_game_against"] = data["points_against"] / data["games"]
    data["league_points_per_game_against"] = league
    data["defense_index"] = _shrunk_index(data["points_per_game_against"], league, data["games"])
    return data


def defense_reference(shots: pd.DataFrame, history: pd.DataFrame) -> dict:
    """Liga e defesas de uma temporada para `player_matchup`.

    `shots` (arremessos) e `history` (box por jogador) já vêm recortados na temporada.
    """
    zones = add_points_allowed_per_game(opponent_zone_defense(shots), shots).drop(columns="zone_label")
    zones = zones.loc[zones["attempts_against"].ge(MIN_DEFENSE_ATTEMPTS)].copy()
    by_zone = zones.groupby("shot_zone_basic")["points_per_game_against"]
    # 1 = defesa que mais cede pontos por jogo (a mais favorável a quem ataca).
    zones["rank"] = by_zone.rank(ascending=False, method="min")
    zones["teams"] = by_zone.transform("size")
    free_throws = free_throws_allowed_per_game(history)
    free_throws = free_throws.loc[free_throws["attempts_against"].ge(MIN_DEFENSE_ATTEMPTS)].copy()
    free_throws["rank"] = free_throws["points_per_game_against"].rank(ascending=False, method="min")
    free_throws["teams"] = len(free_throws)
    return {
        "league": league_zone_rates(shots),
        "zones": zones,
        "free_throws": free_throws,
        "league_ft_pct": history["ftm"].sum() / max(history["fta"].sum(), 1),
    }


def _free_throw_row(games: pd.DataFrame, reference: dict, opponent: str | None) -> dict | None:
    """Lances livres do jogador com os campos de uma zona (`fg_pct` = aproveitamento)."""
    made, attempts = games["ftm"].sum(), games["fta"].sum()
    if not attempts:
        return None
    row = {
        "zone_label": "Lances livres",
        "attempts": int(attempts),
        "makes": int(made),
        "fg_pct": made / attempts,
        "league_fg_pct": reference["league_ft_pct"],
        "diff_fg_pct": made / attempts - reference["league_ft_pct"],
        "points_per_game": made / len(games),
    }
    if opponent in reference["free_throws"].index:
        row |= reference["free_throws"].loc[opponent].drop("games").to_dict()
        row["matchup_points"] = row["points_per_game"] * row["defense_index"]
    return row


def player_matchup(
    shots: pd.DataFrame, games: pd.DataFrame, reference: dict, opponent: str | None = None
) -> dict:
    """Pontos por jogo do jogador em cada zona e nos lances livres, contra a liga e uma defesa (sigla).

    `shots` e `games` (box) são os do jogador na temporada de `reference` (`defense_reference`).
    `matchup_points`: pontos por jogo que a defesa tende a somar (ou tirar) ali; `total` é a soma.
    """
    team_name = TEAM_ABBREVIATION_TO_NAME.get(opponent or "")
    zones = compare_to_league(zone_summary(shots), reference["league"])
    zones["points_per_game"] = zones["points"] / shots["game_id"].nunique()
    free_throws = _free_throw_row(games, reference, opponent if team_name else None)
    points = zones["points_per_game"].sum() + (free_throws["points_per_game"] if free_throws else 0)
    zones["points_share"] = zones["points_per_game"] / (points or 1)
    if free_throws:
        free_throws["points_share"] = free_throws["points_per_game"] / (points or 1)
    total = None
    if team_name:
        defense = reference["zones"]
        rows = defense.loc[defense["defending_team"].eq(team_name)].drop(columns="defending_team")
        zones = zones.merge(rows, on="shot_zone_basic", how="left")
        zones["matchup_points"] = zones["points_per_game"] * zones["defense_index"]
        if zones["matchup_points"].notna().any():
            total = float(zones["matchup_points"].sum()) + (free_throws or {}).get("matchup_points", 0)
    return {"zones": zones, "free_throws": free_throws, "total": total}
