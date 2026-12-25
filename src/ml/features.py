"""Engenharia de variáveis com disponibilidade temporal.

Toda variável de uma linha (jogador × jogo) usa só jogos anteriores à data da partida: as janelas são
somas acumuladas deslocadas uma posição. Ausências contam apenas motivos conhecidos antes do jogo
(lesão, doença, fora do time); "decisão do técnico" não é conhecida antes e fica de fora.

Sem linhas nem odds históricas, nenhuma variável de mercado entra no treino (só prospectivamente).

Desfalques anunciados vêm do boletim oficial da NBA, só com a versão publicada antes do corte
(`report_cutoff`); sem boletim, as variáveis ficam vazias (NaN) e os modelos as tratam como ausentes.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ..entity_ids import normalized_name
from ..live_providers import team_code
from ..official_injuries import NOT_SUBMITTED
from .dataset import STATS

TARGETS = (*STATS, "pra")
WINDOWS = (3, 5, 10, 15)
ROTATION_MINUTES = 15.0
# Só se sabem perto do início do jogo (titulares confirmados, lista de inativos). A plataforma gera
# previsões horas antes; por isso ficam fora do conjunto de produção. Medido no walk-forward de PTS:
# respondem por ~1/3 do ganho do gradient boosting, que continua positivo sem elas.
LATE_FEATURES = frozenset({"starter", "team_missing_minutes"})
# Do boletim oficial, antes do corte: entram em produção (validado em walk-forward pareado, 2026-12-13:
# MAE menor nos 4 mercados e o viés de +0,84 pt com >20 min de desfalques caiu para +0,03).
REPORT_FEATURES = ("team_new_out_minutes", "team_out_minutes_report", "own_questionable", "own_probable")
# O que os desfalcados do boletim vinham produzindo (média de 10 jogos). Só no ajuste em sombra: baixou o log
# loss em 8 de 9 janelas de pontos, mas ainda não há prova nas linhas reais (`registry.shadow_report`).
ABSENT_STATS = ("pts", "reb", "ast", "usage", "guard_minutes", "big_minutes")
SHADOW_FEATURES = tuple(f"{kind}_{s}" for s in ABSENT_STATS for kind in ("absent", "new_absent"))


def production_features(features: list[str]) -> list[str]:
    return [f for f in features if f not in LATE_FEATURES]


def _shifted_sum(frame: pd.DataFrame, keys: list[str], column: str, window: int | None) -> pd.Series:
    """Soma dos `window` valores anteriores do grupo (sem o atual). `None` = todos os anteriores."""
    values = frame[column].fillna(0.0)
    cumulative = values.groupby([frame[k] for k in keys]).cumsum()
    group = cumulative.groupby([frame[k] for k in keys])
    before = group.shift(1).fillna(0.0)
    if window is None:
        return before
    return before - group.shift(window + 1).fillna(0.0)


def _shifted_count(frame: pd.DataFrame, keys: list[str], window: int | None) -> pd.Series:
    position = frame.groupby(keys).cumcount().astype(float)
    return position if window is None else position.clip(upper=window)


def _ratio(numerator: pd.Series, denominator: pd.Series) -> pd.Series:
    return (numerator / denominator.where(denominator > 0)).astype(float)


def team_games(boxes: pd.DataFrame) -> pd.DataFrame:
    """Uma linha por time e jogo, com o que o time fez e o que sofreu, e médias pré-jogo."""
    played = boxes.loc[boxes["played"]]
    sums = ["pts", "reb", "ast", "stl", "blk", "tov", "fg3m", "fga", "fta", "oreb"]
    table = played.groupby(["game_id", "team"], as_index=False).agg(
        {
            **{c: "sum" for c in sums},
            "game_date": "first",
            "season": "first",
            "opponent": "first",
            "home": "first",
            "team_score": "first",
            "opp_score": "first",
        }
    )
    table["poss"] = table["fga"] - table["oreb"] + table["tov"] + 0.44 * table["fta"]
    opponent = table[["game_id", "team", *sums, "poss"]].rename(
        columns={c: f"opp_{c}" for c in [*sums, "poss"]} | {"team": "opponent"}
    )
    table = table.merge(opponent, on=["game_id", "opponent"], how="left")
    table["pace"] = (table["poss"] + table["opp_poss"]) / 2
    table["margin"] = table["team_score"] - table["opp_score"]
    table = table.sort_values(["team", "game_date", "game_id"]).reset_index(drop=True)
    keys = ["team", "season"]
    count = _shifted_count(table, keys, 15)
    for column in [
        "pace",
        "margin",
        *[f"opp_{s}" for s in ("pts", "reb", "ast", "stl", "blk", "tov", "fg3m")],
    ]:
        table[f"{column}_15"] = _ratio(_shifted_sum(table, keys, column, 15), count)
    previous = table.groupby("team")["game_date"].shift(1)
    table["team_rest"] = (table["game_date"] - previous).dt.days.clip(upper=7)
    table["team_b2b"] = table["team_rest"].eq(1).astype(int)
    week = table.set_index("game_date").groupby("team")["game_id"].rolling("7D").count()
    table["team_games_7d"] = week.to_numpy() - 1  # jogos nos 7 dias anteriores
    table["team_game_index"] = table.groupby(["team", "season"]).cumcount()
    # Média da liga até a véspera, para expressar a defesa adversária em relação ao normal.
    for stat in ("pts", "reb", "ast", "stl", "blk", "tov", "fg3m"):
        daily = table.groupby("game_date")[f"opp_{stat}"].mean().sort_index()
        league = daily.groupby(table.groupby("game_date")["season"].first()).transform(
            lambda s: s.expanding().mean().shift(1)
        )
        table[f"league_{stat}"] = table["game_date"].map(league)
    return table


def _missing_minutes(boxes: pd.DataFrame) -> pd.Series:
    """Minutos recentes de jogadores de rotação ausentes por motivo conhecido antes do jogo."""
    frame = boxes[["player_id", "game_date", "game_id", "team", "played", "minutes"]].copy()
    frame = frame.sort_values(["player_id", "game_date"])
    played = frame.loc[frame["played"]]
    after = played.groupby("player_id")["minutes"].transform(lambda s: s.rolling(10, min_periods=3).mean())
    frame["minutes_after"] = after
    frame["minutes_before"] = frame.groupby("player_id")["minutes_after"].transform(
        lambda s: s.ffill().shift(1)
    )
    reason_known = ~boxes.loc[frame.index, "reason_coach"].astype(bool)
    absent = frame.loc[~frame["played"] & reason_known & frame["minutes_before"].ge(ROTATION_MINUTES)]
    return absent.groupby(["game_id", "team"])["minutes_before"].sum()


def report_cutoff(game_date: pd.Series, tipoff: pd.Series) -> pd.Series:
    """Última hora (leste dos EUA) de boletim aceita: 17:00 do dia do jogo ou 1 h antes do início, o que
    vier antes; sem horário de início, 17:00. A versão usada é a última publicada antes disso."""
    return pd.concat([game_date + pd.Timedelta(hours=17), tipoff - pd.Timedelta(hours=1)], axis=1).min(axis=1)


def _report_name(name: str) -> str:
    last, _, first = str(name).partition(",")  # "Murphy III, Trey" (ou "MurphyIII,Trey" no PDF)
    return normalized_name(f"{first} {last}")


def report_features(boxes: pd.DataFrame, report: pd.DataFrame | None) -> pd.DataFrame:
    """Desfalques do boletim oficial por (game_id, player_id) de quem jogou, com `REPORT_FEATURES`.

    - team_out_minutes_report: minutos recentes (média dos últimos 10 jogos antes da data) dos colegas
      Out/Doubtful na versão do corte;
    - team_new_out_minutes: o mesmo, só dos que jogaram o jogo anterior do time (desfalque novo);
    - own_questionable (Questionable/Doubtful) e own_probable: status do próprio jogador;
    - `SHADOW_FEATURES`: o que esses desfalcados produziam, no lugar dos minutos.
    NaN quando o time não tem versão antes do corte ou ela diz "NOT YET SUBMITTED". Nome do boletim
    ("Sobrenome, Nome") liga por nome normalizado + time; só o nome, quando único na temporada.
    """
    out = boxes.loc[boxes["played"], ["game_id", "player_id"]].drop_duplicates().copy()
    for name in (*REPORT_FEATURES, *SHADOW_FEATURES):
        out[name] = np.nan
    if report is None or report.empty:
        return out
    tipoff = boxes["tipoff"] if "tipoff" in boxes else pd.Series(pd.NaT, index=boxes.index)
    games = (
        boxes.assign(tipoff=pd.to_datetime(tipoff))
        .groupby(["game_id", "team"], as_index=False)
        .agg(game_date=("game_date", "first"), tipoff=("tipoff", "first"), season=("season", "first"))
        .sort_values(["team", "game_date", "game_id"])
    )
    games["prev_game"] = games.groupby("team")["game_id"].shift(1)
    games["game_date"] = games["game_date"].astype("datetime64[ns]")
    games["cutoff"] = report_cutoff(games["game_date"], games["tipoff"]).astype("datetime64[ns]")
    report = report.assign(
        report_datetime=pd.to_datetime(report["report_datetime"]).astype("datetime64[ns]"),
        game_date=pd.to_datetime(report["game_date"]).astype("datetime64[ns]"),
    )
    # Versão existe para os dois times do confronto, mesmo sem linha de um deles.
    matchup = report["matchup"].fillna("").str.partition("@")
    versions = pd.concat(
        [report[["game_date", "report_datetime"]].assign(team=matchup[i].map(team_code)) for i in (0, 2)]
    ).drop_duplicates()
    chosen = pd.merge_asof(
        games.sort_values("cutoff"),
        versions.sort_values("report_datetime"),
        left_on="cutoff",
        right_on="report_datetime",
        by=["game_date", "team"],
        allow_exact_matches=False,
    )
    found = chosen["report_datetime"].notna()
    # Invariante contra vazamento: só versões publicadas antes do corte, e o corte antes do jogo.
    assert (chosen.loc[found, "report_datetime"] < chosen.loc[found, "cutoff"]).all()
    assert not (chosen["cutoff"] >= chosen["tipoff"]).any()
    pending = report.loc[report["status"].eq(NOT_SUBMITTED), ["game_date", "team", "report_datetime"]]
    chosen = chosen.merge(
        pending.drop_duplicates().assign(pending=True),
        on=["game_date", "team", "report_datetime"],
        how="left",
    )
    known = chosen.loc[found & chosen["pending"].isna()]

    ids = boxes[["player_id", "player_name", "team", "season"]].drop_duplicates()
    ids = ids.assign(name=ids["player_name"].astype(str).map(normalized_name))
    by_team = ids.groupby(["name", "team"])["player_id"].agg(["nunique", "first"])
    by_name = ids.groupby(["name", "season"])["player_id"].agg(["nunique", "first"])
    rows = report.loc[report["player"].notna() & report["status"].ne(NOT_SUBMITTED)]
    rows = rows.merge(
        known[["game_id", "team", "game_date", "season", "report_datetime", "prev_game"]],
        on=["game_date", "team", "report_datetime"],
    )
    rows = rows.assign(name=rows["player"].map(_report_name))
    team_key = pd.MultiIndex.from_frame(rows[["name", "team"]])
    name_key = pd.MultiIndex.from_frame(rows[["name", "season"]])
    pid = by_team["first"].where(by_team["nunique"].eq(1)).reindex(team_key).to_numpy()
    fallback = by_name["first"].where(by_name["nunique"].eq(1)).reindex(name_key).to_numpy()
    rows = rows.assign(player_id=np.where(pd.isna(pid), fallback, pid))
    rows = rows.dropna(subset=["player_id"]).astype({"player_id": "int64"})
    rows = rows.drop_duplicates(["game_id", "team", "player_id"], keep="last")

    # Minutos recentes: média dos últimos 10 jogos disputados em datas anteriores à do jogo.
    guard = boxes["position"].fillna("").str.upper().str.contains("G")
    produced = boxes[["player_id", "game_date", "minutes", "pts", "reb", "ast"]].assign(
        usage=boxes["fga"] + 0.44 * boxes["fta"] + boxes["tov"],
        guard_minutes=boxes["minutes"].where(guard, 0.0),
        big_minutes=boxes["minutes"].where(~guard, 0.0),
    )
    played = produced.loc[boxes["played"] & boxes["minutes"].notna()]
    played = played.astype({"game_date": "datetime64[ns]"}).sort_values(["player_id", "game_date"])
    recent = ["minutes", *ABSENT_STATS]
    played[recent] = (
        played.groupby("player_id")[recent].rolling(10, min_periods=1).mean().reset_index(level=0, drop=True)
    )
    played = played.rename(columns={"minutes": "m10"})
    played = played.drop_duplicates(["player_id", "game_date"], keep="last")
    rows = pd.merge_asof(
        rows.sort_values("game_date"),
        played.sort_values("game_date"),
        on="game_date",
        by="player_id",
        allow_exact_matches=False,
    ).fillna(dict.fromkeys(("m10", *ABSENT_STATS), 0.0))
    previous = boxes.loc[boxes["played"], ["game_id", "team", "player_id"]].drop_duplicates()
    previous = previous.rename(columns={"game_id": "prev_game"}).astype({"prev_game": float})
    rows = rows.astype({"prev_game": float}).merge(
        previous.assign(prev_played=True), on=["prev_game", "team", "player_id"], how="left"
    )
    absent = rows["status"].isin(["Out", "Doubtful"])
    newly = absent & rows["prev_played"].eq(True)
    rows["out_min"], rows["new_out_min"] = rows["m10"].where(absent, 0.0), rows["m10"].where(newly, 0.0)
    for stat in ABSENT_STATS:
        rows[f"absent_{stat}"] = rows[stat].where(absent, 0.0)
        rows[f"new_absent_{stat}"] = rows[stat].where(newly, 0.0)
    team = rows.groupby(["game_id", "team"])[["out_min", "new_out_min", *SHADOW_FEATURES]].sum()
    team = known[["game_id", "team"]].merge(team, on=["game_id", "team"], how="left").fillna(0.0)
    team = team.rename(columns={"out_min": "team_out_minutes_report", "new_out_min": "team_new_out_minutes"})
    own = rows.assign(
        own_questionable=rows["status"].isin(["Questionable", "Doubtful"]).astype(float),
        own_probable=rows["status"].eq("Probable").astype(float),
    )[["game_id", "player_id", "own_questionable", "own_probable"]]
    keyed = boxes.loc[boxes["played"], ["game_id", "team", "player_id"]].drop_duplicates()
    result = keyed.merge(team, on=["game_id", "team"], how="left").merge(
        own, on=["game_id", "player_id"], how="left"
    )
    has_report = result["team_new_out_minutes"].notna()
    for name in ("own_questionable", "own_probable"):
        result[name] = result[name].fillna(0.0).where(has_report)  # fora do boletim = sem status
    columns = ["game_id", "player_id", *REPORT_FEATURES, *SHADOW_FEATURES]
    return result[columns].drop_duplicates(["game_id", "player_id"])


def current_method(frame: pd.DataFrame, stat: str) -> pd.DataFrame:
    """Reprodução vetorizada de `markets.player_market_prior` (o método em produção).

    Taxa por minuto 60% últimos 5 / 40% temporada; minutos 70% últimos 5 / 30% temporada; com menos de
    5 jogos na temporada, mistura com os 10 jogos anteriores a ela. Exige jogo nos últimos 14 dias.
    """
    keys = ["player_id", "season"]
    out = pd.DataFrame(index=frame.index)
    n_cur = _shifted_count(frame, keys, None)
    s5, m5 = _shifted_sum(frame, keys, stat, 5), _shifted_sum(frame, keys, "minutes", 5)
    s40, m40 = _shifted_sum(frame, keys, stat, 40), _shifted_sum(frame, keys, "minutes", 40)
    n5, n40 = n_cur.clip(upper=5), n_cur.clip(upper=40)
    rate = 0.6 * _ratio(s5, m5) + 0.4 * _ratio(s40, m40)
    minutes = 0.7 * _ratio(m5, n5) + 0.3 * _ratio(m40, n40)
    reference = _ratio(s40, n40)
    # Os 10 jogos anteriores ao início da temporada (só pesam enquanto há menos de 5 jogos nela).
    p_stat, p_min = (
        _shifted_sum(frame, ["player_id"], stat, 10),
        _shifted_sum(frame, ["player_id"], "minutes", 10),
    )
    p_n = _shifted_count(frame, ["player_id"], 10)
    first = frame.groupby(keys).cumcount().eq(0)
    pre = pd.DataFrame({"s": p_stat.where(first), "m": p_min.where(first), "n": p_n.where(first)})
    pre = pre.groupby([frame["player_id"], frame["season"]]).transform("first")
    has_prev = pre["n"].gt(0) & pre["m"].gt(0)
    weight = (n_cur / 5).clip(upper=1.0)
    blend = has_prev & weight.lt(1)
    rate = rate.where(~blend, weight * rate + (1 - weight) * _ratio(pre["s"], pre["m"]))
    reference = reference.where(~blend, weight * reference + (1 - weight) * _ratio(pre["s"], pre["n"]))
    minutes = minutes.where(~blend, weight * minutes + (1 - weight) * _ratio(pre["m"], pre["n"]))
    minutes = minutes.clip(0, 48)
    out["mean"] = rate.clip(lower=0.001) * minutes
    out["reference_mean"] = reference
    total = _shifted_count(frame, ["player_id"], None)
    last_game = frame.groupby(keys)["game_date"].shift(1)
    recent = (frame["game_date"] - last_game).dt.days.le(14)
    out["eligible"] = total.ge(3) & n_cur.ge(1) & recent
    # Dispersão: variância dos últimos 20 jogos normalizados pelos minutos esperados.
    per_minute = _ratio(frame[stat], frame["minutes"])
    tmp = frame.assign(_r=per_minute, _r2=per_minute**2)
    n20 = _shifted_count(tmp, ["player_id"], 20)
    r1, r2 = _shifted_sum(tmp, ["player_id"], "_r", 20), _shifted_sum(tmp, ["player_id"], "_r2", 20)
    var_rate = ((r2 - r1**2 / n20) / (n20 - 1)).where(n20 > 1)
    variance = np.maximum.reduce(
        [
            (var_rate * minutes**2).fillna(0).to_numpy(),
            out["mean"].to_numpy() * 1.3,
            out["mean"].to_numpy() + 0.1,
        ]
    )
    out["shape"] = np.clip(out["mean"] ** 2 / (variance - out["mean"]), 1.0, 60.0)
    return out


def build_features(boxes: pd.DataFrame, report: pd.DataFrame | None = None) -> tuple[pd.DataFrame, list[str]]:
    """Linhas de jogos disputados com variáveis pré-jogo, alvos e o método atual por mercado.
    `report`: versões do boletim oficial (`official_injuries.COLUMNS`); sem ele, `REPORT_FEATURES` = NaN."""
    boxes = boxes.copy()
    boxes["reason_coach"] = False
    if "reason" in boxes:
        boxes["reason_coach"] = boxes["reason"].fillna("").str.upper().str.contains("COACH")
    missing = _missing_minutes(boxes)
    teams = team_games(boxes)
    frame = (
        boxes.loc[boxes["played"]].sort_values(["player_id", "game_date", "game_id"]).reset_index(drop=True)
    )

    features: list[str] = []

    def add(name: str, values: pd.Series) -> None:
        frame[name] = values.astype(float)
        features.append(name)

    keys = ["player_id", "season"]
    frame["fg3a"] = frame["fg3a"].fillna(0)
    frame["usage_raw"] = frame["fga"] + 0.44 * frame["fta"] + frame["tov"]
    # Participação no time: denominadores do próprio jogo, divididos depois em janelas.
    team_cols = teams[["game_id", "team", "fga", "fta", "tov", "reb", "ast", "pts"]].rename(
        columns=lambda c: c if c in {"game_id", "team"} else f"team_{c}"
    )
    frame = frame.merge(team_cols, on=["game_id", "team"], how="left")
    frame["team_usage_raw"] = frame["team_fga"] + 0.44 * frame["team_fta"] + frame["team_tov"]
    frame = frame.sort_values(["player_id", "game_date", "game_id"]).reset_index(drop=True)

    for window in WINDOWS:
        n = _shifted_count(frame, ["player_id"], window)
        add(f"minutes_{window}", _ratio(_shifted_sum(frame, ["player_id"], "minutes", window), n))
    n_season = _shifted_count(frame, keys, None)
    add("season_games", n_season)
    add("history_games", _shifted_count(frame, ["player_id"], None))
    add("minutes_season", _ratio(_shifted_sum(frame, keys, "minutes", None), n_season))
    add("minutes_trend", frame["minutes_3"] - frame["minutes_10"])
    add(
        "starter_5",
        _ratio(_shifted_sum(frame, ["player_id"], "starter", 5), _shifted_count(frame, ["player_id"], 5)),
    )
    add("starter", frame["starter"])  # titularidade é anunciada antes do jogo
    n10 = _shifted_count(frame, ["player_id"], 10)
    minutes10 = _shifted_sum(frame, ["player_id"], "minutes", 10)
    for stat in TARGETS:
        for window in WINDOWS:
            n = _shifted_count(frame, ["player_id"], window)
            add(f"{stat}_mean{window}", _ratio(_shifted_sum(frame, ["player_id"], stat, window), n))
        add(f"{stat}_season", _ratio(_shifted_sum(frame, keys, stat, None), n_season))
        squares = frame.assign(_sq=frame[stat] ** 2)
        total = _shifted_sum(frame, ["player_id"], stat, 10)
        sumsq = _shifted_sum(squares, ["player_id"], "_sq", 10)
        add(f"{stat}_std10", np.sqrt(((sumsq - total**2 / n10) / (n10 - 1)).clip(lower=0).where(n10 > 1)))
        add(f"{stat}_rate10", _ratio(total, minutes10))
        median = frame.groupby("player_id")[stat].transform(
            lambda s: s.shift(1).rolling(10, min_periods=3).median()
        )
        add(f"{stat}_median10", median)
    pts10, fga10, fta10 = (_shifted_sum(frame, ["player_id"], c, 10) for c in ("pts", "fga", "fta"))
    add("ts_10", _ratio(pts10, 2 * (fga10 + 0.44 * fta10)))
    add("fg_pct_10", _ratio(_shifted_sum(frame, ["player_id"], "fgm", 10), fga10))
    add(
        "fg3_pct_10",
        _ratio(
            _shifted_sum(frame, ["player_id"], "fg3m", 10), _shifted_sum(frame, ["player_id"], "fg3a", 10)
        ),
    )
    for name, own, team in (
        ("usage_10", "usage_raw", "team_usage_raw"),
        ("reb_share_10", "reb", "team_reb"),
        ("ast_share_10", "ast", "team_ast"),
        ("pts_share_10", "pts", "team_pts"),
    ):
        add(
            name,
            _ratio(_shifted_sum(frame, ["player_id"], own, 10), _shifted_sum(frame, ["player_id"], team, 10)),
        )

    # Ausência do próprio jogador: jogos do time perdidos desde a última partida.
    frame = frame.merge(
        teams[
            [
                "game_id",
                "team",
                "team_game_index",
                "team_rest",
                "team_b2b",
                "team_games_7d",
                "pace_15",
                "margin_15",
            ]
        ],
        on=["game_id", "team"],
        how="left",
    )
    frame = frame.sort_values(["player_id", "game_date", "game_id"]).reset_index(drop=True)
    previous_index = frame.groupby(keys)["team_game_index"].shift(1)
    same_team = frame.groupby(keys)["team"].shift(1).eq(frame["team"])
    missed = (frame["team_game_index"] - previous_index - 1).where(same_team, 0).fillna(0).clip(lower=0)
    add("missed_games", missed)
    add("returning", missed.ge(3).astype(int))
    last = frame.groupby("player_id")["game_date"].shift(1)
    add("days_rest", (frame["game_date"] - last).dt.days.clip(upper=30).fillna(30))
    add("b2b", frame["team_b2b"].fillna(0))
    add("games_7d", frame["team_games_7d"].fillna(0))
    add("home", frame["home"])
    add("playoffs", frame["playoffs"])
    add("team_pace_15", frame["pace_15"])
    add("team_net_15", frame["margin_15"])
    keys_missing = pd.MultiIndex.from_frame(frame[["game_id", "team"]])
    add(
        "team_missing_minutes",
        pd.Series(missing.reindex(keys_missing).fillna(0).to_numpy(), index=frame.index),
    )
    frame = frame.merge(report_features(boxes, report), on=["game_id", "player_id"], how="left")
    for name in REPORT_FEATURES:
        add(name, frame[name])

    opponent = teams[
        [
            "game_id",
            "team",
            "pace_15",
            "margin_15",
            *[f"opp_{s}_15" for s in STATS],
            *[f"league_{s}" for s in STATS],
        ]
    ]
    opponent = opponent.rename(columns=lambda c: c if c == "game_id" else f"def_{c}").rename(
        columns={"def_team": "opponent"}
    )
    frame = frame.merge(opponent, on=["game_id", "opponent"], how="left")
    add("opp_pace_15", frame["def_pace_15"])
    add("expected_pace", (frame["team_pace_15"] + frame["def_pace_15"]) / 2)
    add("strength_diff", frame["team_net_15"] - frame["def_margin_15"])
    for stat in STATS:
        # Quanto o adversário cede da estatística, em relação à média da liga até a véspera.
        add(f"opp_allows_{stat}", _ratio(frame[f"def_opp_{stat}_15"], frame[f"def_league_{stat}"]))
    position = frame["position"].fillna("").str.upper()
    add("pos_guard", position.str.contains("G").astype(int))
    add("pos_center", position.str.contains("C").astype(int))

    frame = frame.sort_values(["player_id", "game_date", "game_id"]).reset_index(drop=True)
    for stat in TARGETS:
        current = current_method(frame, stat)
        frame[f"cur_{stat}"] = current["mean"]
        frame[f"cur_shape_{stat}"] = current["shape"]
        frame[f"ref_{stat}"] = current["reference_mean"]
        frame[f"cur_ok_{stat}"] = current["eligible"]
    frame = frame.sort_values(["game_date", "game_id", "player_id"]).reset_index(drop=True)
    return frame, features
