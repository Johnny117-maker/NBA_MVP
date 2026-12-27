"""Monta o quadro do dia: jogos, projeções, cards de oportunidade e alertas.

Cards "priced" usam uma odd real consultada; cards "reading" são leituras estatísticas
contra uma linha de referência da própria plataforma, sem odd, sem EV e sem classificação
acima de "Sem vantagem estatística".
"""

from __future__ import annotations

import logging
import math
import sqlite3
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import norm

from ..daily_games import EASTERN
from ..data_quality import bulletin_usable
from ..entity_ids import normalized_name
from ..injuries import injury_snapshot
from ..live_providers import ApiKeys, team_code
from ..live_store import called_off_games, game_kickoffs, get_state, read_live_games, set_state
from ..live_types import LiveGame, utc_now
from . import grading, pinnacle_close
from .backtest import calibrate_over, fit_calibration, probability_backtest
from .markets import (
    PROP_MARKETS,
    add_market_columns,
    load_market_history,
    player_market_prior,
    player_profile,
    side_probabilities,
)
from .odds import edge, expected_value, implied_probability, no_vig_probabilities
from .odds_feed import SGO_STATS
from .team_ratings import head_to_head, rest_days, team_game_table, team_summary
from .tracker import fill_closing_odds, line_movements, settle_bets

ML_STATE_PREFIX = "ml_projections:"  # gravado por src/ml/inference.run_projections

logger = logging.getLogger(__name__)

READING_MARKETS = ("pts", "reb", "ast", "pra", "fg3m")
MAX_READINGS = 12
MIN_READING_PROBABILITY = 0.55  # depois da calibração
CALIBRATION_DAYS = 14


def today_et(now: datetime | None = None) -> date:
    return (now or utc_now()).astimezone(EASTERN).date()


# ---------------------------------------------------------------- contexto (cacheado por versão do banco)
_CACHE: dict[tuple, dict] = {}


def _db_version(db_path: Path) -> int:
    return db_path.stat().st_mtime_ns if db_path.exists() else 0


def load_context(db_path: str | Path) -> dict:
    """Histórico, tabela de times e grupos por jogador. Recalcula só quando o banco muda."""
    path = Path(db_path)
    key = ("context", str(path), _db_version(path))
    # Lê e devolve pela variável local: outra thread pode limpar o cache entre a gravação e a leitura.
    context = _CACHE.get(key)
    if context is None:
        history = load_market_history(path)
        table = team_game_table(history) if not history.empty else pd.DataFrame()
        context = {
            "history": history,
            "team_table": table,
            "by_player": {pid: rows for pid, rows in history.groupby("player_id", sort=False)}
            if not history.empty
            else {},
            "player_aliases": _player_aliases(path),
        }
        _CACHE.clear()
        _CACHE[key] = context
    return context


MAX_PAST_SEASONS = 2


def past_season_years(db_path: str | Path, season: str) -> list[int]:
    """Anos finais das temporadas anteriores já baixadas (2026 = 2025-26), da mais antiga à mais nova."""
    from ..history_sources import history_root
    from ..ml.dataset import TAG

    end = int(season[:4]) + 1
    folder = history_root(db_path) / TAG
    years = range(end - MAX_PAST_SEASONS, end)
    return [y for y in years if (folder / f"player_box_{y}.parquet").exists()]


def past_history(db_path: str | Path, history: pd.DataFrame) -> pd.DataFrame:
    """Temporadas anteriores (regular e playoffs) dos arquivos da ESPN, no formato e com os IDs do banco.

    Só lê os arquivos; o banco e as projeções não mudam. Fica fora quem não atuou na temporada atual.
    """
    from ..ml.dataset import load_player_boxes
    from ..ml.inference import link_players

    path = Path(db_path)
    key = ("past", str(path), _db_version(path))
    cached = _CACHE.get(key)
    if cached is not None:
        return cached["history"]
    season = history["season"].max()
    years = past_season_years(path, season)
    past = pd.DataFrame()
    if years:
        end = int(season[:4]) + 1
        boxes = load_player_boxes(path, years[0])
        boxes = boxes.loc[boxes["played"]]
        # O vínculo ESPN → NBA usa o time atual dos dois lados; o ID da ESPN vale para todas as temporadas.
        latest = boxes.loc[boxes["season"].eq(end)].sort_values("game_date").groupby("player_id").tail(1)
        current = history.loc[history["season"].eq(season)]
        links = link_players(latest, current, date(2200, 1, 1))
        past = boxes.loc[boxes["season"].isin(years) & boxes["player_id"].isin(links)].copy()
        past["player_id"] = past["player_id"].map(links)
        past["season"] = past["season"].map(lambda y: f"{y - 1}-{y % 100:02d}")
        past = add_market_columns(past.rename(columns={"home": "is_home"}))
    _CACHE[key] = {"history": past}
    return past


def _player_aliases(path: Path) -> dict[int, int]:
    """ID provisório → oficial (`entity_ids.reconcile_official_player`): liquida o que foi salvo antes."""
    if not path.exists():
        return {}
    try:
        with closing(sqlite3.connect(path, timeout=15)) as connection:
            return dict(connection.execute("SELECT alias, canonical_id FROM player_id_aliases"))
    except sqlite3.OperationalError:  # banco antigo ou de teste sem a tabela
        return {}


def team_predictions(db_path: str | Path, games: list[LiveGame], day: date) -> dict[str, dict]:
    """Modelo de times (vitória, margem, total) por jogo; vazio se o histórico não basta."""
    from ..data import load_real_games
    from ..model import train_models
    from ..nba_teams import TEAM_ABBREVIATION_TO_NAME
    from ..today_picks import build_matchup_pick

    path = Path(db_path)
    key = ("teams", str(path), _db_version(path), day.isoformat())
    cached = _CACHE.get(key)
    if cached is not None:
        return cached
    result: dict[str, dict] = {}
    try:
        history = load_real_games(path)
        history = history.loc[pd.to_datetime(history["game_date"]).dt.date < day]
        bundle = train_models(history)
    except (ValueError, KeyError):
        _CACHE[key] = result
        return result
    margin_sigma = float(bundle.win_model.sigma)
    total_sigma = float(
        bundle.metrics.get("total_sigma") or math.hypot(bundle.residual_std_home, bundle.residual_std_away)
    )
    for game in games:
        row = pd.Series(
            {
                "home_team_name": TEAM_ABBREVIATION_TO_NAME.get(game.home, game.home),
                "away_team_name": TEAM_ABBREVIATION_TO_NAME.get(game.away, game.away),
            }
        )
        try:
            pick = build_matchup_pick(bundle, history, row, day)
        except (ValueError, KeyError):
            continue
        p = pick.prediction
        result[game.key] = {
            "home_win_probability": p.home_win_probability,
            "away_win_probability": p.away_win_probability,
            "home_points": p.home_score,
            "away_points": p.away_score,
            "margin": p.home_score - p.away_score,
            "total": p.home_score + p.away_score,
            "margin_sigma": margin_sigma,
            "total_sigma": total_sigma,
            "home_sigma": bundle.residual_std_home,
            "away_sigma": bundle.residual_std_away,
            "confidence": pick.confidence,
            "history_age_days": pick.history_age_days,
            "factors": [{"name": n, "value": float(v)} for n, v in p.factors[:4]],
            "brier_score": bundle.metrics.get("brier_score"),
        }
    _CACHE[key] = result
    return result


def prop_calibration(db_path: str | Path, context: dict, day: date) -> dict | None:
    """Calibração das probabilidades de props, ajustada só com jogos antes de `day`.

    Guardada no estado por (dia, último jogo do histórico): recalcula uma vez por atualização.
    """
    history = context["history"]
    if history.empty:
        return None
    before = history.loc[history["game_date"].lt(pd.Timestamp(day))]
    if before.empty:
        return None
    version = f"{day.isoformat()}|{before['game_date'].max().date().isoformat()}|{len(before)}"
    saved = get_state(db_path, "prop_calibration", {}) or {}
    if saved.get("version") == version:
        return saved.get("calibration")
    calibration = fit_calibration(probability_backtest(before, days=CALIBRATION_DAYS))
    set_state(db_path, "prop_calibration", {"version": version, "calibration": calibration})
    return calibration


def game_side_probability(projection: dict, quote: dict, home: str) -> float:
    """Probabilidade do lado cotado em moneyline, spread, total ou team_total."""
    is_home = quote["team"] == home
    if quote["market"] == "moneyline":
        return projection["home_win_probability"] if is_home else projection["away_win_probability"]
    if quote["market"] == "spread":
        margin = projection["margin"] if is_home else -projection["margin"]
        return float(norm.cdf((margin + quote["line"]) / projection["margin_sigma"]))
    if quote["market"] == "total":
        over = float(norm.sf((quote["line"] - projection["total"]) / projection["total_sigma"]))
        return over if quote["side"] == "Over" else 1 - over
    raise ValueError(f"Mercado de jogo sem modelo: {quote['market']}")


# ---------------------------------------------------------------- cards
def _best_quotes(quotes: list[dict], group: tuple[str, ...]) -> list[dict]:
    """Melhor preço por seleção (mesma linha e lado) entre as casas, com a referência sem margem."""
    if not quotes:
        return []
    frame = pd.DataFrame(quotes)
    keys = [k for k in (*group, "line", "side") if k in frame]
    frame["_line"] = frame["line"].fillna(-999)
    keys = [k if k != "line" else "_line" for k in keys]
    best = frame.sort_values("odds", ascending=False).groupby(keys, as_index=False, dropna=False).first()
    rows = best.drop(columns="_line").to_dict("records")
    # Probabilidade sem margem da mesma casa, quando os dois lados estão cotados.
    for row in rows:
        line = row["line"] if row["line"] is not None and not pd.isna(row["line"]) else None
        if row["side"] in {"win", "cover"}:
            # Moneyline/spread: o outro lado é o adversário na mesma casa, com a linha invertida.
            mask = (
                (frame["bookmaker"] == row["bookmaker"])
                & (frame["market"] == row["market"])
                & (frame["side"] == row["side"])
                & (frame["team"] != row["team"])
                & (frame["_line"] == (-line if line is not None else -999))
            )
        else:
            other_side = {"Over": "Under", "Under": "Over"}.get(row["side"])
            if other_side is None:
                continue
            mask = (
                (frame["bookmaker"] == row["bookmaker"])
                & (frame["side"] == other_side)
                & (frame["_line"] == (line if line is not None else -999))
            )
            for k in group:
                mask &= frame[k] == row[k]
        if mask.any():
            row["fair_probability"] = no_vig_probabilities(
                row["odds"], float(frame.loc[mask, "odds"].iloc[0])
            )[0]
    return rows


# Margem mediana medida em data/predictions.sqlite (2026-12-25): props 19.030 linhas, jogos 308.
PROP_OVERROUND, GAME_OVERROUND = 1.067, 1.047


def _fair_or_typical(quote: dict | None, odds: float, overround: float) -> float:
    """Probabilidade sem margem; sem o outro lado cotado, tira a margem típica (cotação de um lado só
    não pode subir no ranking de chance só por carregar a margem)."""
    return (quote or {}).get("fair_probability") or implied_probability(odds) / overround


def compare_sources(cards: list[dict], line: float) -> dict:
    """Mercado e média com o modelo em cada lado cotado na linha, e o lado mais provável.

    `cards`: os do quadro para um jogador e mercado. A média e as exclusões são as do próprio card, para o
    painel não divergir do quadro nem apontar o que ele exclui (Under com a projeção acima da linha).
    """
    quoted = [c for c in cards if c["line"] == line and c["odds"]]
    sides = {
        c["side"]: {
            "market": _fair_or_typical(c, c["odds"], PROP_OVERROUND),
            "two_sided": c["fair_probability"] is not None,
            "average": c["hit_probability"],
            "odds": c["odds"],
            "bookmaker": c["bookmaker"],
        }
        for c in quoted
    }
    if not quoted:
        return {"sides": sides, "pick": None, "note": "Sem cotação de casa nesta linha hoje", "risks": []}
    best = max(quoted, key=lambda c: c["hit_probability"])
    pick, note = None, None
    if best["hit_probability"] < 0.5:
        note = "Nenhum lado cotado chega a 50%"
    elif grading.under_against_projection(best["side"], best["projection"], line):
        note = grading.UNDER_ABOVE_PROJECTION
    elif best["market"] in SGO_STATS:
        note = grading.UNPROVEN_MARKET
    elif not best["top_pick_eligible"]:
        note = (
            "Jogador fora, em dúvida ou com poucos jogos na temporada, sem boletim de lesões válido "
            "ou odd consultada há mais de 2 h"
        )
    else:
        pick = {"side": best["side"], "probability": best["hit_probability"]}
    return {"sides": sides, "pick": pick, "note": note, "risks": best["risks"]}


def quote_age(updated_at: str | None, now: datetime) -> float | None:
    stamp = pd.to_datetime(updated_at, utc=True, errors="coerce")
    return None if pd.isna(stamp) else max(0.0, (now - stamp.to_pydatetime()).total_seconds() / 60)


def _movement_key(quote: dict) -> tuple[str, str, str]:
    return quote["game_key"], quote["selection_key"], quote["bookmaker"]


def _player_card(
    game: LiveGame,
    player: dict,
    market: str,
    prior: dict,
    profile: dict,
    side: str,
    line: float,
    quote: dict | None,
    ctx: grading.Context,
    movement: dict | None,
    calibration: dict | None,
    ml: dict | None = None,
) -> dict:
    """`ml`: projeção do modelo aprovado para esta linha (`_ml_projection`); sem ela, método atual."""
    probs = side_probabilities(prior["mean"], prior["shape"], line)
    over = calibrate_over(probs["over"], calibration)
    if ml:
        probs = {"over": ml["over"], "under": ml["under"], "push": 0.0, "low": ml["low"], "high": ml["high"]}
        over = ml["over"]
    raw = probs["over"] if side == "Over" else probs["under"]
    p = over if side == "Over" else max(0.0, 1.0 - over - probs["push"])
    mean = ml["mean"] if ml else prior["mean"]
    odds = quote["odds"] if quote else None
    ev = expected_value(p, odds, probs["push"]) if odds else None
    edge_value = edge(p, odds) if odds else None
    market_p = ((quote or {}).get("fair_probability") or implied_probability(odds)) if odds else None
    assessment = grading.assess(p, ev, edge_value, ctx, market_p, grading.PROP_VALIDATED_RANGE)
    against = grading.under_against_projection(side, mean, line)
    unproven = quote is not None and market in SGO_STATS
    if against or unproven:
        if grading.GRADE_RANK[assessment.grade] < grading.GRADE_RANK[grading.NO_EDGE]:
            assessment.grade = grading.NO_EDGE
        reason = grading.UNDER_ABOVE_PROJECTION if against else grading.UNPROVEN_MARKET
        assessment.reasons = [reason, *assessment.reasons]
    if ml and not ml.get("injury_report", True):
        assessment.risks.append("Projeção sem o boletim oficial de lesões deste jogo, ainda não publicado")
    # Chance de acerto: média do modelo com o mercado sem margem (cada um sozinho erra mais).
    hit_p = (p + _fair_or_typical(quote, odds, PROP_OVERROUND)) / 2 if odds else None
    label = PROP_MARKETS[market].label
    base = (ml["base_over"] if side == "Over" else 1 - ml["base_over"]) if ml else raw
    return {
        "id": f"{game.key}|player|{player['player_id']}|{market}|{side}|{line}",
        "type": "priced" if quote else "reading",
        "bet_type": "player",
        "game_key": game.key,
        "matchup": f"{game.away} @ {game.home}",
        "tipoff": game.kickoff,
        "player_id": int(player["player_id"]),
        "selection": player["player_name"],
        "team": player["team"],
        "opponent": game.away if player["team"] == game.home else game.home,
        "market": market,
        "market_label": label,
        "side": side,
        "line": line,
        "line_source": f"Casa: {quote['bookmaker']}"
        if quote
        else "Referência estatística da plataforma (sem casa)",
        "odds": odds,
        "bookmaker": quote["bookmaker"] if quote else None,
        "quote_updated_at": quote.get("updated_at") if quote else None,
        "fair_probability": quote.get("fair_probability") if quote else None,
        "projection": mean,
        "low": probs["low"],
        "high": probs["high"],
        "difference": mean - line,
        "probability": p,
        # Motor: a P antes da recalibração nas linhas reais (entrada do ajuste do dia seguinte).
        "raw_probability": base,
        "calibrated": bool(ml) or calibration is not None,
        "push_probability": probs["push"],
        "implied_probability": implied_probability(odds) if odds else None,
        "edge": edge_value,
        "expected_value": ev,
        "hit_probability": hit_p,
        **_shadow(ml, side, base, (quote or {}).get("fair_probability")),
        "top_pick_eligible": hit_p is not None
        and not unproven
        and not grading.prop_excluded(ctx, side, mean, line),
        "top_pick": False,
        "grade": assessment.grade,
        "confidence": assessment.confidence,
        "risks": assessment.risks,
        "reasons": assessment.reasons,
        "expected_minutes": prior["minutes"],
        "injury_status": ctx.injury_status,
        "rest_days": None,
        "profile": profile,
        "line_movement": movement,
        "model": ml["model"] if ml else CURRENT_METHOD,
    }


def _shadow(ml: dict | None, side: str, base: float, fair: float | None) -> dict:
    """Chances alternativas do motor, só para medir (`ml.registry.shadow_report`); nenhum palpite as usa."""
    from ..ml.calibration import blend

    over, weight = (ml or {}).get("shadow_over"), (ml or {}).get("market_weight")
    return {
        "shadow_probability": None if over is None else over if side == "Over" else 1 - over,
        "shadow_hit_probability": float(blend(base, fair, weight)) if fair and weight is not None else None,
    }


CURRENT_METHOD = {
    "source": "metodo_atual",
    "label": "Método atual",
    "reliability": (
        "Sem modelo aprovado neste mercado: média ponderada recente, calibrada nos últimos jogos; "
        "não considera a defesa do adversário."
    ),
}


def _ml_projection(
    state: dict | None, player_id: int, market: str, line: float, team: str | None = None
) -> dict | None:
    from ..ml.inference import lookup

    found = lookup(state, player_id, market, line, team)
    info = ((state or {}).get("markets") or {}).get(market)
    if found is None or info is None:
        return None
    test = info["test"]
    return found | {
        "market_weight": info.get("market_weight"),
        "model": {
            "source": "ml",
            "label": "Modelo aprendido",
            # Versão gravada na memória de previsões: modelo aprovado + ajuste do dia (dados e código).
            "version": (f"{info['version']}+{info['fit']}" if info.get("fit") else info["version"])
            + ("" if found["injury_report"] else "+sem-boletim"),
            "selected": info["selected"],
            "reliability": (
                f"Validado fora da amostra: erro {test['improvement']:.1%} menor que o método atual em "
                f"{test['test_rows']:,} previsões ({test['fold_wins']}/{test['folds']} janelas); "
                f"ECE {test['ece']:.3f}."
            ).replace(",", "."),
        },
    }


def scheduled_projections(
    db_path: str | Path, day: date, player_id: int, team: str, opponent: str | None, is_home: bool
) -> dict[str, dict]:
    """Pontos, rebotes e assistências do modelo do site para o jogo marcado nesse dia, por mercado.

    Vazio quando times e mando não são os de um jogo da agenda do dia ou o jogador não foi projetado.
    """
    code, rival = team_code(team), team_code(opponent)
    pair = (code, rival) if is_home else (rival, code)
    if not any((g.home, g.away) == pair for g in read_live_games(db_path, day.isoformat())):
        return {}
    players = (get_state(db_path, ML_STATE_PREFIX + day.isoformat(), None) or {}).get("players") or {}
    found = {market: players.get(f"{player_id}|{market}") for market in ("pts", "reb", "ast")}
    return {market: item for market, item in found.items() if item and item.get("team") in (None, code)}


def _game_card(
    game: LiveGame, projection: dict, quote: dict, ctx: grading.Context, movement: dict | None
) -> dict:
    p = game_side_probability(projection, quote, game.home)
    odds = quote["odds"]
    ev, edge_value = expected_value(p, odds), edge(p, odds)
    market_p = quote.get("fair_probability") or implied_probability(odds)
    assessment = grading.assess(p, ev, edge_value, ctx, market_p)
    projected = (
        projection["total"]
        if quote["market"] == "total"
        else (projection["margin"] if quote["team"] == game.home else -projection["margin"])
    )
    labels = {"moneyline": "Vencedor (moneyline)", "spread": "Handicap (spread)", "total": "Total de pontos"}
    selection = quote["team"] if quote["market"] != "total" else f"{game.away} @ {game.home}"
    return {
        "id": f"{game.key}|game|{quote['team']}|{quote['market']}|{quote['side']}|{quote['line']}",
        "type": "priced",
        "bet_type": "game",
        "game_key": game.key,
        "matchup": f"{game.away} @ {game.home}",
        "tipoff": game.kickoff,
        "player_id": None,
        "selection": selection,
        "team": quote["team"],
        "opponent": None,
        "market": quote["market"],
        "market_label": labels[quote["market"]],
        "side": quote["side"],
        "line": quote["line"],
        "line_source": f"Casa: {quote['bookmaker']}",
        "odds": odds,
        "bookmaker": quote["bookmaker"],
        "quote_updated_at": quote.get("updated_at"),
        "fair_probability": quote.get("fair_probability"),
        "projection": projected,
        "low": None,
        "high": None,
        "difference": None,
        "probability": p,
        "push_probability": 0.0,
        "implied_probability": implied_probability(odds),
        "edge": edge_value,
        "expected_value": ev,
        # O modelo de jogos não acrescenta informação ao mercado: a chance é só a do mercado.
        "hit_probability": _fair_or_typical(quote, odds, GAME_OVERROUND),
        "top_pick_eligible": not grading.hard_excluded(ctx, quote["side"], projected, quote["line"]),
        "top_pick": False,
        "grade": assessment.grade,
        "confidence": assessment.confidence,
        "risks": assessment.risks,
        "reasons": assessment.reasons,
        "expected_minutes": None,
        "injury_status": None,
        "rest_days": None,
        "profile": None,
        "line_movement": movement,
    }


def _roster(context: dict, game: LiveGame, day: date) -> list[dict]:
    history = context["history"]
    if history.empty:
        return []
    before = history.loc[history["game_date"].lt(pd.Timestamp(day))]
    latest = before.groupby("player_id").tail(1)
    latest = latest.loc[latest["team"].isin([game.home, game.away]) & latest["season"].eq(game.season)]
    return latest[["player_id", "player_name", "team"]].to_dict("records")


def _cv(prior: dict) -> float:
    return math.sqrt(1 / max(prior["mean"], 1e-6) + 1 / prior["shape"])


def _record(tracker_path: str | Path, cards: list[dict], day: date, calibration: dict | None) -> bool:
    """Memória de previsões: todas as cotadas e todas as leituras, antes do filtro de exibição.

    False = não gravou; o quadro avisa e a próxima montagem tenta de novo.
    """
    from ..ml.tracking import predictions_path, record_predictions

    versions = {
        "player": (
            f"calib-{calibration['start']}-{calibration['end']}-a{calibration['intercept']:.3f}"
            f"-b{calibration['slope']:.3f}"
            if calibration
            else "sem-calibracao"
        ),
        "game": f"treino-antes-de-{day.isoformat()}",
    }
    try:
        record_predictions(predictions_path(tracker_path), cards, day.isoformat(), versions)
    except sqlite3.Error:
        logger.warning("Falha ao gravar a memória de previsões", exc_info=True)
        return False
    return True


def build_board(
    db_path: str | Path,
    tracker_path: str | Path,
    day: date | None = None,
    now: datetime | None = None,
) -> dict:
    now = now or utc_now()
    day = day or today_et(now)
    context = load_context(db_path)
    history, table = context["history"], context["team_table"]
    games = read_live_games(db_path, day.isoformat())
    day_ts = pd.Timestamp(day)

    injury_rows, injury_state = injury_snapshot(db_path)
    bulletin_ok = bulletin_usable(injury_state)
    injuries = {normalized_name(str(r.player)): str(r.status) for r in injury_rows.itertuples()}

    quotes: list[dict] = get_state(db_path, f"odds_board:{day.isoformat()}", []) or []
    movements = line_movements(tracker_path, [g.key for g in games])
    projections = team_predictions(db_path, games, day)
    calibration = prop_calibration(db_path, context, day)
    ml_state = get_state(db_path, ML_STATE_PREFIX + day.isoformat(), None)
    summary = team_summary(table, as_of=day_ts) if not table.empty else pd.DataFrame()
    teams = {row["team"]: row for row in summary.to_dict("records")} if not summary.empty else {}

    cards: list[dict] = []
    readings: list[dict] = []
    game_rows = []
    for game in games:
        open_for_bets = game.state == "pre" and game.kickoff and pd.to_datetime(game.kickoff, utc=True) > now
        rest = {t: rest_days(table, t, day_ts) if not table.empty else None for t in (game.home, game.away)}
        projection = projections.get(game.key)
        game_quotes = [q for q in quotes if q["game_key"] == game.key]
        team_injuries = [
            {"player": str(r.player), "team": str(r.team), "status": str(r.status), "injury": str(r.injury)}
            for r in injury_rows.itertuples()
            if str(r.team) in {game.home, game.away} and str(r.status) != "Disponível"
        ]
        game_cards: list[dict] = []
        if open_for_bets and projection:
            for quote in _best_quotes([q for q in game_quotes if q["kind"] == "game"], ("market", "team")):
                ctx = grading.Context(
                    season_games=min(int(teams.get(quote["team"], {}).get("games", 0)), 82),
                    history_games=int(teams.get(quote["team"], {}).get("games", 0)),
                    coefficient_of_variation=0.3,
                    injury_bulletin_ok=bulletin_ok,
                    quote_age_minutes=quote_age(quote.get("updated_at"), now),
                    line_moved=bool(movements.get(_movement_key(quote), {}).get("moved")),
                    back_to_back=rest.get(quote["team"]) == 1,
                )
                game_cards.append(
                    _game_card(
                        game,
                        projection,
                        quote,
                        ctx,
                        movements.get(_movement_key(quote)),
                    )
                )
        if open_for_bets:
            prop_quotes = [q for q in game_quotes if q["kind"] == "player"]
            by_name: dict[str, list[dict]] = {}
            for q in prop_quotes:
                by_name.setdefault(q["name_key"], []).append(q)
            for player in _roster(context, game, day):
                player_rows = context["by_player"].get(player["player_id"])
                if player_rows is None:
                    continue
                name_key = normalized_name(player["player_name"])
                status = injuries.get(name_key)
                opponent = game.away if player["team"] == game.home else game.home
                priced_markets = {q["market"] for q in by_name.get(name_key, [])}
                for market in sorted(priced_markets | set(READING_MARKETS)):
                    prior = player_market_prior(player_rows, market, game.season, day_ts)
                    if prior is None or prior["season_games"] < 3:
                        continue
                    if (
                        prior["reference_mean"] < PROP_MARKETS[market].min_season_mean
                        and market not in priced_markets
                    ):
                        continue
                    ctx = grading.Context(
                        season_games=prior["season_games"],
                        history_games=prior["history_games"],
                        coefficient_of_variation=_cv(prior),
                        injury_status=status,
                        injury_bulletin_ok=bulletin_ok,
                        back_to_back=rest.get(player["team"]) == 1,
                    )
                    profile = player_profile(
                        player_rows.loc[player_rows["game_date"].lt(day_ts)], market, opponent
                    )
                    if market in priced_markets:
                        market_quotes = [q for q in by_name[name_key] if q["market"] == market]
                        for quote in _best_quotes(market_quotes, ("market",)):
                            mv_key = _movement_key(quote)
                            ctx.quote_age_minutes = quote_age(quote.get("updated_at"), now)
                            ctx.line_moved = bool(movements.get(mv_key, {}).get("moved"))
                            card = _player_card(
                                game,
                                player,
                                market,
                                prior,
                                profile,
                                quote["side"],
                                quote["line"],
                                quote,
                                ctx,
                                movements.get(mv_key),
                                calibration,
                                _ml_projection(
                                    ml_state, player["player_id"], market, quote["line"], player["team"]
                                ),
                            )
                            card["rest_days"] = rest.get(player["team"])
                            game_cards.append(card)
                    elif (
                        market in READING_MARKETS
                        and prior["minutes"] >= 15
                        and status not in grading.OUT_STATUSES
                    ):
                        line = math.floor(prior["reference_mean"]) + 0.5
                        ml = _ml_projection(ml_state, player["player_id"], market, line, player["team"])
                        probs = side_probabilities(prior["mean"], prior["shape"], line)
                        over = ml["over"] if ml else calibrate_over(probs["over"], calibration)
                        side = "Over" if over >= 1 - over - (0 if ml else probs["push"]) else "Under"
                        card = _player_card(
                            game, player, market, prior, profile, side, line, None, ctx, None, calibration, ml
                        )
                        card["rest_days"] = rest.get(player["team"])
                        if not grading.under_against_projection(card["side"], card["projection"], line):
                            readings.append(card)
        cards.extend(game_cards)
        priced_good = [
            c for c in game_cards if grading.GRADE_RANK[c["grade"]] <= grading.GRADE_RANK[grading.MODERATE]
        ]
        avoid_reasons = []
        if projection and projection["history_age_days"] > 14:
            avoid_reasons.append("Histórico dos times com mais de 14 dias")
        if len([i for i in team_injuries if i["status"] in grading.UNCONFIRMED_STATUSES]) >= 3:
            avoid_reasons.append("Três ou mais atletas com participação não confirmada")
        if not bulletin_ok:
            avoid_reasons.append("Boletim de lesões indisponível")
        if projection is None:
            avoid_reasons.append("Sem projeção do modelo de times")
        game_rows.append(
            {
                "game_key": game.key,
                "home": game.home,
                "away": game.away,
                "state": game.state,
                "tipoff": game.kickoff,
                "home_score": game.home_score,
                "away_score": game.away_score,
                "open_for_bets": bool(open_for_bets),
                "projection": projection,
                "rest": rest,
                "home_team": _team_brief(teams.get(game.home)),
                "away_team": _team_brief(teams.get(game.away)),
                "injuries": team_injuries,
                "head_to_head": head_to_head(table, game.home, game.away) if not table.empty else [],
                "opportunities": len(priced_good),
                "best_expected_value": max((c["expected_value"] for c in priced_good), default=None),
                "avoid_reasons": avoid_reasons,
                "odds_available": bool(game_quotes),
            }
        )

    # Sem o motor do dia não há indicação: o método reserva acerta só o que a casa já diz (decisão do dono).
    for card in grading.select_top_picks(cards) if ml_state is not None else []:
        card["top_pick"] = True
    order = lambda c: (  # noqa: E731
        not c["top_pick"],
        -c["hit_probability"] if c["top_pick"] else 0.0,
        grading.GRADE_RANK[c["grade"]],
        -(c["expected_value"] or -9),
    )
    cards.sort(key=order)
    # Leituras sem odd: as de maior confiança estatística e maior afastamento da linha de referência.
    conf_rank = {"Alta": 0, "Média": 1, "Baixa": 2}
    readings.sort(key=lambda c: (conf_rank[c["confidence"]], -abs(c["probability"] - 0.5)))
    predictions_saved = _record(tracker_path, cards + readings, day, calibration)
    readings = [
        c
        for c in readings
        if c["probability"] >= MIN_READING_PROBABILITY and (not c["risks"] or c["confidence"] != "Baixa")
    ][:MAX_READINGS]
    line_alerts = [
        {"selection": f"{selection.split('|')[0]} · {game_key.split(':', 1)[-1]}", "detail": value}
        for (game_key, selection, _book), value in movements.items()
        if value["moved"]
    ]
    return {
        "day": day.isoformat(),
        "generated_at": now.isoformat(timespec="seconds"),
        "games": game_rows,
        "cards": cards,
        "readings": readings,
        "line_alerts": line_alerts,
        "data_status": {
            "odds_available": bool(quotes),
            "odds_count": len(quotes),
            "odds_sources": sorted(
                {q.get("source", "The Odds API") for q in quotes},
                reverse=True,
            ),
            "injury_bulletin_ok": bulletin_ok,
            "injury_updated_at": injury_state.get("source_updated"),
            "history_last_game": history["game_date"].max().date().isoformat() if not history.empty else None,
            "history_rows": int(len(history)),
            "prop_calibration": calibration,
            "predictions_saved": predictions_saved,
            "engine_ready": ml_state is not None,  # False = quadro montado com o método reserva
            "min_reading_probability": MIN_READING_PROBABILITY,
        },
    }


def settle_tracker(
    db_path: str | Path, tracker_path: str | Path, today: str, keys: ApiKeys | None = None
) -> int:
    """Preenche os fechamentos e liquida as apostas de dias encerrados. Devolve quantas liquidou."""
    context = load_context(db_path)
    if context["history"].empty:
        return 0
    fill_closing_odds(tracker_path, game_kickoffs(db_path))
    settled = settle_bets(
        tracker_path,
        context["history"],
        context["team_table"],
        today,
        context["player_aliases"],
        called_off_games(db_path, today),
    )
    pinnacle_close.fill(db_path, tracker_path, today, keys)
    return settled


def _team_brief(row: dict | None) -> dict | None:
    if row is None:
        return None
    keys = (
        "team",
        "record",
        "last10",
        "home_record",
        "away_record",
        "ortg",
        "drtg",
        "net",
        "net_last10",
        "pace",
        "form",
    )
    return {k: (float(row[k]) if isinstance(row[k], np.floating) else row[k]) for k in keys}
