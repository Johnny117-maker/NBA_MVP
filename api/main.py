"""API do NBA Analytics Lab: expõe os modelos e a lógica de apostas de `src/` ao frontend.

Executar: `python -m uvicorn api.main:app` (porta 8000; `--reload` só ao editar o código).
Nenhuma regra estatística mora aqui: as rotas só chamam `src/betting` e `src/`.
"""

from __future__ import annotations

import json
import math
import os
import threading
import time
from contextlib import asynccontextmanager
from datetime import date, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from src import store
from src.app_paths import data_path
from src.betting import service, tracker
from src.betting.backtest import calibration_report, probability_backtest
from src.betting.grading import GRADE_RANK, GRADES, MAX_TOP_PICKS, one_side_per_line
from src.betting.markets import (
    PROP_MARKETS,
    filter_games,
    games_by_season,
    hit_rates,
    player_market_prior,
    player_profile,
    side_probabilities,
)
from src.betting.odds import expected_value
from src.betting.odds_feed import fetch_game_odds, fetch_prop_odds
from src.betting.parlay import Leg, analyze_parlay
from src.betting.team_ratings import team_summary
from src.live_providers import FeedClient, ProviderError
from src.live_store import connect_state, get_state, set_state
from src.logging_setup import configure_logging
from src.ml import inference, tracking
from src.provider_settings import load_api_keys
from src.season_sync import SeasonSync, auto_sync_enabled

from .ml import router as ml_router
from .schemas import BetIn, BetPatch, ParlayIn, ParlayOut, clean

configure_logging()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # O mesmo monitor do Streamlit (jogos, resultados, lesões): sem ele o banco local não atualiza.
    sync = SeasonSync(db_path(), load_api_keys()).start() if auto_sync_enabled() else None
    yield
    if sync is not None:
        sync.stop()


app = FastAPI(
    lifespan=lifespan,
    title="NBA Analytics Lab API",
    version="1.0.0",
    description="Projeções, probabilidades calibradas, EV e acompanhamento de palpites. "
    "Probabilidades experimentais; não é recomendação de aposta.",
)
WEB_ORIGINS = os.environ.get("NBA_WEB_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(",")
app.add_middleware(CORSMiddleware, allow_origins=WEB_ORIGINS, allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def reject_foreign_writes(request: Request, call_next):
    """O CORS só impede outro site de *ler* a resposta; um POST simples dele ainda executaria
    (ex.: gastar créditos da The Odds API). Escritas vindas de origem não liberada são recusadas.
    Sem `Origin` (curl, scripts, testes) o pedido não veio de um navegador em outro site."""
    origin = request.headers.get("origin")
    if request.method not in {"GET", "HEAD", "OPTIONS"} and origin is not None and origin not in WEB_ORIGINS:
        return JSONResponse({"detail": "Origem não autorizada."}, status_code=403)
    return await call_next(request)


BOARD_TTL_SECONDS = 120
_board_lock = threading.Lock()
_odds_lock = threading.Lock()
app.include_router(ml_router)
_board_cache: dict[str, tuple[float, dict]] = {}
_report_cache: dict[tuple, Any] = {}


def db_path() -> Path:
    return Path(store.DEFAULT_DB_PATH)


def tracker_path() -> Path:
    return Path(os.environ.get("NBA_TRACKER_PATH") or data_path("bet_tracker.sqlite"))


def _parse_day(day: str | None) -> date | None:
    if day is None:
        return None
    try:
        return date.fromisoformat(day)
    except ValueError as error:
        raise HTTPException(422, "Data inválida; use AAAA-MM-DD.") from error


def get_board(day: date | None = None, refresh: bool = False) -> dict:
    today = service.today_et()
    if day in (None, today):
        inference.ensure_projections(db_path(), today)  # 1ª abertura do dia: o motor calcula em segundo plano
    key = (day or today).isoformat()
    with _board_lock:
        cached = _board_cache.get(key)
        if cached and not refresh and time.monotonic() - cached[0] < BOARD_TTL_SECONDS:
            return cached[1]
        board = clean(service.build_board(db_path(), tracker_path(), day))
        _board_cache[key] = (time.monotonic(), board)
        return board


def _find_card(card_id: str) -> dict:
    board = get_board(_parse_day(card_id.split(":", 1)[0]))
    for card in board["cards"] + board["readings"]:
        if card["id"] == card_id:
            return card
    raise HTTPException(404, "Palpite não encontrado no quadro atual (linha mudou ou jogo começou).")


# ---------------------------------------------------------------- saúde e visão geral
@app.get("/api/health")
def health() -> dict:
    board = get_board()
    keys = load_api_keys()
    return {
        "status": "ok",
        "day": board["day"],
        "generated_at": board["generated_at"],
        "data": board["data_status"],
        "odds_key_configured": bool(keys.odds),
        "tracker_path": str(tracker_path()),
    }


@app.get("/api/board")
def board(day: str | None = None, refresh: bool = False) -> dict:
    return get_board(_parse_day(day), refresh)


@app.get("/api/overview")
def overview() -> dict:
    data = get_board()
    counts = {grade: 0 for grade in GRADES}
    for card in data["cards"]:
        counts[card["grade"]] += 1
    top = [c for c in data["cards"] if c.get("top_pick")][:3]  # cards já vêm com as indicações à frente
    bets = tracker.list_bets(tracker_path())
    return {
        "day": data["day"],
        "games": len(data["games"]),
        "open_games": sum(g["open_for_bets"] for g in data["games"]),
        "grade_counts": counts,
        "top_opportunities": top,
        "readings": len(data["readings"]),
        "line_alerts": len(data["line_alerts"]),
        "data": data["data_status"],
        "tracker": clean(tracker.metrics(bets)["by_kind"]) if not bets.empty else {},
    }


# ---------------------------------------------------------------- jogos e times
@app.get("/api/games")
def games(day: str | None = None) -> list[dict]:
    return get_board(_parse_day(day))["games"]


@app.get("/api/games/{game_key}")
def game(game_key: str) -> dict:
    data = get_board(_parse_day(game_key.split(":", 1)[0]))
    row = next((g for g in data["games"] if g["game_key"] == game_key), None)
    if row is None:
        raise HTTPException(404, "Jogo não encontrado.")
    return {
        **row,
        "cards": [c for c in data["cards"] if c["game_key"] == game_key],
        "readings": [c for c in data["readings"] if c["game_key"] == game_key],
    }


@app.get("/api/teams")
def teams() -> list[dict]:
    table = service.load_context(db_path())["team_table"]
    if table.empty:
        return []
    return clean(team_summary(table).to_dict("records"))


# ---------------------------------------------------------------- jogadores
def _history() -> pd.DataFrame:
    return service.load_context(db_path())["history"]


@app.get("/api/players")
def players(q: str = "", limit: int = Query(25, ge=1, le=200)) -> list[dict]:
    history = _history()
    if history.empty:
        return []
    season = history["season"].max()
    current = history.loc[history["season"].eq(season)]
    latest = current.groupby("player_id").tail(1)
    if q:
        latest = latest.loc[latest["player_name"].str.contains(q, case=False, regex=False)]
    counts = current.groupby("player_id").size()
    rows = [
        {
            "player_id": int(r.player_id),
            "player_name": r.player_name,
            "team": r.team,
            "games": int(counts[r.player_id]),
        }
        for r in latest.itertuples(index=False)
    ]
    return sorted(rows, key=lambda r: -r["games"])[:limit]


@app.get("/api/players/leaders")
def leaders(
    market: str = "pts", min_games: int = Query(5, ge=1), limit: int = Query(50, ge=1, le=300)
) -> list[dict]:
    if market not in PROP_MARKETS:
        raise HTTPException(422, f"Mercado desconhecido: {market}")
    history = _history()
    if history.empty:
        return []
    season = history["season"].max()
    current = history.loc[history["season"].eq(season)]
    rows = []
    for pid, group in current.groupby("player_id"):
        if len(group) < min_games:
            continue
        values = group[market].astype(float)
        mean = float(values.mean())
        std = float(values.std(ddof=1)) if len(values) > 1 else 0.0
        rows.append(
            {
                "player_id": int(pid),
                "player_name": group["player_name"].iloc[-1],
                "team": group["team"].iloc[-1],
                "games": int(len(group)),
                "season_mean": mean,
                "last5": float(values.tail(5).mean()),
                "last10": float(values.tail(10).mean()),
                "std": std,
                "consistency": float(np.clip(1 - std / mean, 0, 1)) if mean else None,
                "minutes": float(group["minutes"].mean()),
                "usage": float(group["usage_pct"].mean()) if group["usage_pct"].notna().any() else None,
            }
        )
    return clean(sorted(rows, key=lambda r: -r["season_mean"])[:limit])


@app.get("/api/players/{player_id}")
def player(
    player_id: int,
    market: str = "pts",
    line: float | None = None,
    venue: Literal["home", "away"] | None = None,
    versus: str | None = None,
    rest: Literal["b2b", "1", "2+"] | None = None,
    min_minutes: float = Query(0, ge=0, le=60),
    without: Annotated[list[int] | None, Query()] = None,
    seasons: int = Query(1, ge=1, le=service.MAX_PAST_SEASONS + 1),
) -> dict:
    """Os filtros recortam só o histórico (`games` e `hit_rates`); a projeção não muda com eles."""
    if market not in PROP_MARKETS:
        raise HTTPException(422, f"Mercado desconhecido: {market}")
    context = service.load_context(db_path())
    rows = context["by_player"].get(player_id)
    if rows is None:
        raise HTTPException(404, "Jogador sem histórico.")
    day = service.today_et()
    board = get_board()
    team = rows["team"].iloc[-1]
    profile = player_profile(rows, market, games=None, shooting=True)
    prior = player_market_prior(rows, market, rows["season"].iloc[-1], pd.Timestamp(day))
    # Cotações de hoje no quadro: sem linha informada, a da casa vem antes da referência estatística.
    quotes = [
        c
        for c in board["cards"]
        if c["player_id"] == player_id and c["market"] == market and c["type"] == "priced"
    ]
    game = next((g for g in board["games"] if team in (g["home"], g["away"])), None)
    projection = None
    if prior is not None:
        if line is not None:
            reference, source = line, "Informada"
        elif quotes:
            # Linha principal: preço justo mais perto de 50% (não a de maior EV, que lidera o quadro).
            main = min(
                quotes,
                key=lambda q: (abs((q["fair_probability"] or q["implied_probability"]) - 0.5), q["line"]),
            )
            reference, source = main["line"], f"Casa: {main['bookmaker']}"
        else:
            reference, source = (
                math.floor(prior["reference_mean"]) + 0.5,
                "Referência estatística da plataforma",
            )
        probs = side_probabilities(prior["mean"], prior["shape"], reference)
        ml_state = get_state(db_path(), service.ML_STATE_PREFIX + day.isoformat(), None)
        ml = service._ml_projection(ml_state, player_id, market, reference, team) if game else None
        if ml:
            projection = {
                "mean": ml["mean"],
                "over": ml["over"],
                "under": ml["under"],
                "raw_over": ml["base_over"],
                "low": ml["low"],
                "high": ml["high"],
                "model": ml["model"]["label"],
            }
        else:
            from src.betting.backtest import calibrate_over

            over = calibrate_over(probs["over"], board["data_status"].get("prop_calibration"))
            projection = {
                "mean": prior["mean"],
                "over": over,
                "under": max(0.0, 1 - over - probs["push"]),
                "raw_over": probs["over"],
                "low": probs["low"],
                "high": probs["high"],
                "model": service.CURRENT_METHOD["label"],
            }
        projection |= {"minutes": prior["minutes"], "line": reference, "line_source": source}
    reference_line = projection["line"] if projection else line
    history = context["history"]
    season = rows["season"].iloc[-1]
    past_years = service.past_season_years(db_path(), season)
    span = history.loc[history["season"].eq(season)]
    if seasons > 1 and past_years:
        past = service.past_history(db_path(), history)
        wanted = [f"{y - 1}-{y % 100:02d}" for y in past_years if y > int(season[:4]) + 1 - seasons]
        span = pd.concat([past.loc[past["season"].isin(wanted)], span], ignore_index=True)
    all_games, teammates = games_by_season(span.loc[span["player_id"].eq(player_id)], span, market)
    games = filter_games(all_games, venue, versus, rest, min_minutes, without or ())
    values = [g["value"] for g in games]
    return clean(
        {
            "player_id": player_id,
            "player_name": rows["player_name"].iloc[-1],
            "team": team,
            "market": market,
            "market_label": PROP_MARKETS[market].label,
            "markets": {k: m.label for k, m in PROP_MARKETS.items()},
            "profile": profile,
            "games": games,
            "filter_options": {
                "opponents": sorted({g["opponent"] for g in all_games}),
                "past_seasons": len(past_years),
                "teammates": teammates,
                "teams": sorted(set(history["team"]) - {team}),
            },
            "projection": projection,
            "hit_rates": hit_rates(values, reference_line) if reference_line is not None else [],
            "comparison": service.compare_sources(quotes, projection["line"]) if projection else None,
            "opponent": (game["away"] if game["home"] == team else game["home"]) if game else None,
        }
    )


MIN_ZONE_ATTEMPTS_AGAINST = 30  # abaixo disso a defesa na zona fica sem posição no ranking


def _shot_reference(season: str) -> dict:
    """Referência da liga e defesa por zona na temporada, recalculadas só quando o banco muda."""
    from src.shot_features import (
        add_points_allowed_per_game,
        free_throws_allowed_per_game,
        league_zone_rates,
        opponent_zone_defense,
    )
    from src.shot_storage import read_shots_for_zone_reference

    path = db_path()
    key = ("shots", str(path), service._db_version(path), season)
    cached = service._CACHE.get(key)
    if cached is None:
        shots = read_shots_for_zone_reference(path)
        shots = shots.loc[shots["season"].eq(season)]
        defense = add_points_allowed_per_game(opponent_zone_defense(shots), shots)
        defense = defense.loc[defense["attempts_against"].ge(MIN_ZONE_ATTEMPTS_AGAINST)].copy()
        by_zone = defense.groupby("shot_zone_basic")["points_per_game_against"]
        # 1 = defesa que mais cede pontos por jogo na zona (a mais favorável ao arremessador).
        defense["rank"] = by_zone.rank(ascending=False, method="min")
        defense["teams"] = by_zone.transform("size")
        history = service.load_context(path)["history"]
        history = history.loc[history["season"].eq(season)]
        free_throws = free_throws_allowed_per_game(history)
        free_throws = free_throws.loc[free_throws["attempts_against"].ge(MIN_ZONE_ATTEMPTS_AGAINST)].copy()
        free_throws["rank"] = free_throws["points_per_game_against"].rank(ascending=False, method="min")
        free_throws["teams"] = len(free_throws)
        zone_counts = shots.groupby(["player_id", "shot_zone_basic"]).size().unstack(fill_value=0)
        cached = {
            "league": league_zone_rates(shots),
            "defense": defense,
            "free_throws": free_throws,
            "league_ft_pct": history["ftm"].sum() / max(history["fta"].sum(), 1),
            "zone_frequency": zone_counts.div(zone_counts.sum(axis=1), axis=0),
        }
        service._CACHE[key] = cached
    return cached


def _free_throws(player_id: int, season: str, opponent: str | None, reference: dict) -> dict | None:
    """Lances livres do jogador na temporada com os campos de uma zona (`fg_pct` = aproveitamento)."""
    rows = service.load_context(db_path())["by_player"].get(player_id)
    rows = rows.loc[rows["season"].eq(season)] if rows is not None else None
    if rows is None or not rows["fta"].sum():
        return None
    made, attempts = rows["ftm"].sum(), rows["fta"].sum()
    row = {
        "zone_label": "Lances livres",
        "attempts": int(attempts),
        "makes": int(made),
        "fg_pct": made / attempts,
        "league_fg_pct": reference["league_ft_pct"],
        "diff_fg_pct": made / attempts - reference["league_ft_pct"],
        "points_per_game": made / len(rows),
    }
    if opponent in reference["free_throws"].index:
        row |= reference["free_throws"].loc[opponent].drop("games").to_dict()
        row["matchup_points"] = row["points_per_game"] * row["defense_index"]
    return row


@app.get("/api/players/{player_id}/shots")
def player_shots(player_id: int, opponent: str | None = None) -> dict:
    """Zonas de arremesso e lances livres do jogador contra a liga e, se informado, a defesa do adversário.

    `matchup_points`: pontos por jogo que essa defesa tende a somar (ou tirar) do jogador na zona.
    """
    from src.nba_teams import TEAM_ABBREVIATION_TO_NAME
    from src.shot_features import compare_to_league, zone_summary
    from src.shot_storage import read_player_shots

    shots = read_player_shots(db_path(), player_id=player_id)
    team_name = TEAM_ABBREVIATION_TO_NAME.get(opponent or "")
    if shots.empty:
        return {
            "season": None,
            "games": 0,
            "attempts": 0,
            "zones": [],
            "opponent": None,
            "matchup_total": None,
            "free_throws": None,
        }
    season = shots["season"].max()
    shots = shots.loc[shots["season"].eq(season)]
    reference = _shot_reference(season)
    zones = compare_to_league(zone_summary(shots), reference["league"])
    games = int(shots["game_id"].nunique())
    zones["points_per_game"] = zones["points"] / games
    free_throws = _free_throws(player_id, season, opponent if team_name else None, reference)
    total = zones["points_per_game"].sum() + (free_throws["points_per_game"] if free_throws else 0)
    zones["points_share"] = zones["points_per_game"] / (total or 1)
    if free_throws:
        free_throws["points_share"] = free_throws["points_per_game"] / (total or 1)
    matchup_total = None
    if team_name:
        defense = reference["defense"].drop(columns="zone_label")
        rows = defense.loc[defense["defending_team"].eq(team_name)].drop(columns="defending_team")
        zones = zones.merge(rows, on="shot_zone_basic", how="left")
        zones["matchup_points"] = zones["points_per_game"] * zones["defense_index"]
        if zones["matchup_points"].notna().any():
            matchup_total = float(zones["matchup_points"].sum())
            matchup_total += (free_throws or {}).get("matchup_points", 0)
    return clean(
        {
            "season": season,
            "games": games,
            "attempts": int(len(shots)),
            "zones": zones.drop(columns=["avg_distance"]).to_dict("records"),
            "opponent": opponent if team_name else None,
            "matchup_total": matchup_total,
            "free_throws": free_throws,
        }
    )


@app.get("/api/players/{player_id}/similar")
def player_similar(
    player_id: int, market: str = "pts", opponent: str | None = None, n: int = Query(8, ge=1, le=20)
) -> dict:
    """Semelhantes pelo perfil da temporada e, com `opponent`, como produziram contra ele."""
    from src.history_store import history_root
    from src.play_types import load_positions
    from src.similar_players import main_lines, player_vectors, similar_players, versus_opponent

    if market not in PROP_MARKETS:
        raise HTTPException(422, f"Mercado desconhecido: {market}")
    context = service.load_context(db_path())
    rows = context["by_player"].get(player_id)
    if rows is None:
        raise HTTPException(404, "Jogador sem histórico.")
    history = context["history"]
    season = rows["season"].iloc[-1]
    zones = _shot_reference(season)["zone_frequency"]
    similar = similar_players(player_vectors(history, season, zones, include=player_id), player_id, n)
    current = history.loc[history["season"].eq(season)]
    by_player = current.groupby("player_id")[market]
    known = load_positions(history_root(db_path())).dropna(subset=["player_id"])
    positions = dict(zip(known["player_id"].astype(int), known["position"], strict=True))
    players = [
        {
            "player_id": int(pid),
            "player_name": r.player_name,
            "team": r.team,
            "position": positions.get(int(pid)),
            "games": int(r.games),
            "minutes": r.minutes,
            "pts": r.pts,
            "reb": r.reb,
            "ast": r.ast,
            "market_mean": float(by_player.get_group(pid).mean()),
            "market_last5": float(by_player.get_group(pid).tail(5).mean()),
            "similarity": r.similarity,
        }
        for pid, r in similar.iterrows()
    ]
    games: list[dict] = []
    summary = None
    if opponent and len(similar):
        lines = main_lines(tracking.database_predictions_path(db_path()), market)
        versus = versus_opponent(history, similar, opponent, market, season, lines)
        games = versus.to_dict("records")
        priced = versus.dropna(subset=["line"])
        summary = {
            "games": int(len(versus)),
            "above_own_mean": int(versus["diff_pct"].gt(0).sum()),
            "mean_diff_pct": float(versus["diff_pct"].mean()) if len(versus) else None,
            "with_line": int(len(priced)),
            "over": int(priced["side"].eq("Over").sum()),
            "under": int(priced["side"].eq("Under").sum()),
        }
    return clean(
        {
            "season": season,
            "market": market,
            "opponent": opponent,
            "players": players,
            "versus": games,
            "summary": summary,
        }
    )


@app.get("/api/players/{player_id}/play-types")
def player_play_types(player_id: int, opponent: str | None = None) -> dict:
    """Pontos por tipo de jogada (Synergy, temporada) e a defesa do adversário em cada tipo."""
    from src.history_store import history_root
    from src.play_types import PLAY_TYPE_LABELS, load_play_types, team_defense_ranks

    rows = service.load_context(db_path())["by_player"].get(player_id)
    if rows is None:
        raise HTTPException(404, "Jogador sem histórico.")
    season = rows["season"].iloc[-1]
    data = load_play_types(season, history_root(db_path()))
    offense = data.loc[data["kind"].eq("player_offense") & data["player_id"].eq(player_id)].copy()
    if offense.empty:
        return {"season": season, "play_types": [], "opponent": None}
    offense["points_per_game"] = offense["points"] / offense["games"]
    offense["points_share"] = offense["points"] / offense["points"].sum()
    offense["label"] = offense["play_type"].map(PLAY_TYPE_LABELS).fillna(offense["play_type"])
    keep = ["play_type", "label", "games", "possessions", "points", "points_per_game", "points_share", "ppp"]
    offense = offense[[*keep, "frequency", "percentile"]]
    defense = team_defense_ranks(data)
    defense = defense.loc[defense["team"].eq(opponent)] if opponent else defense.iloc[:0]
    if len(defense):
        columns = {"ppp": "opp_ppp", "rank": "opp_rank", "teams": "opp_teams"}
        offense = offense.merge(
            defense[["play_type", *columns]].rename(columns=columns), on="play_type", how="left"
        )
    return clean(
        {
            "season": season,
            "play_types": offense.sort_values("points", ascending=False).to_dict("records"),
            "opponent": opponent if len(defense) else None,
        }
    )


# ---------------------------------------------------------------- oportunidades e múltiplas
@app.get("/api/opportunities")
def opportunities(min_grade: str = "Oportunidade moderada", market: str | None = None) -> dict:
    if min_grade not in GRADE_RANK:
        raise HTTPException(422, f"Classificação desconhecida: {min_grade}")
    data = get_board()
    cards = [c for c in data["cards"] if GRADE_RANK[c["grade"]] <= GRADE_RANK[min_grade]]
    if market:
        cards = [c for c in cards if c["market"] == market]
    return {
        "cards": cards,
        "avoid": [c for c in data["cards"] if c["grade"] == "Evitar aposta"][:20],
        "readings": data["readings"],
        "data": data["data_status"],
    }


@app.post("/api/parlay", response_model=ParlayOut)
def parlay(body: ParlayIn) -> dict:
    if len(body.card_ids) > body.max_legs:
        raise HTTPException(422, f"Máximo de {body.max_legs} seleções.")
    if len(set(body.card_ids)) != len(body.card_ids):
        raise HTTPException(422, "Seleção repetida.")
    cards = [_find_card(card_id) for card_id in body.card_ids]
    legs = [
        Leg(
            id=c["id"],
            game_key=c["game_key"],
            probability=c["probability"],
            odds=c["odds"],
            kind=c["bet_type"],
            market=c["market"],
            side=c["side"],
            player_id=c.get("player_id"),
            team=c.get("team"),
            label=" ".join(
                str(x) for x in (c["selection"], c["market_label"], c["side"], c["line"]) if x is not None
            ),
        )
        for c in cards
    ]
    context = service.load_context(db_path())
    try:
        result = analyze_parlay(legs, context["history"], context["team_table"], stake=body.stake)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return clean({**result, "selections": cards})


# ---------------------------------------------------------------- bet tracker
def _settle_finished() -> int:
    """Fecha os registros do Tracker e confere as previsões do motor com o box score. Barato sem pendentes.

    Só no botão "liquidar" (POST /api/bets/settle); a tarefa diária faz o mesmo. GETs não gravam resultados.
    """
    context = service.load_context(db_path())
    args = (context["history"], context["team_table"], service.today_et().isoformat())
    memory = tracking.predictions_path(tracker_path())
    aliases = context["player_aliases"]
    if memory.exists():
        tracking.settle_predictions(memory, *args, aliases)
    return tracker.settle_bets(tracker_path(), *args, aliases)


@app.get("/api/bets")
def bets(kind: str | None = None) -> list[dict]:
    if kind is not None and kind not in (*tracker.KINDS, tracker.AUTO_KIND, tracker.ALL_DAY_KIND):
        raise HTTPException(422, "Tipo inválido.")
    return clean(tracker.list_bets(tracker_path(), kind).to_dict("records"))


@app.post("/api/bets", status_code=201)
def add_bet(body: BetIn) -> dict:
    card = _find_card(body.card_id)
    odds = body.odds or card["odds"]
    if body.kind == "apostado" and odds is None:
        raise HTTPException(422, "Informe a odd obtida: este palpite não tem odd real consultada.")
    ev = expected_value(card["probability"], odds, card.get("push_probability") or 0.0) if odds else None
    try:
        bet_id = tracker.add_bet(
            tracker_path(),
            _bet_from_card(card)
            | {
                "kind": body.kind,
                "odds": odds,
                "bookmaker": body.bookmaker or card.get("bookmaker"),
                "expected_value": ev,
                "stake": body.stake,
            },
        )
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return {"id": bet_id}


def _bet_from_card(card: dict) -> dict:
    return {
        "game_date": card["game_key"].split(":", 1)[0],
        "game_key": card["game_key"],
        "matchup": card["matchup"],
        "bet_type": card["bet_type"],
        "market": card["market"],
        "side": card["side"],
        "line": card["line"],
        "selection": card["selection"],
        "player_id": card.get("player_id"),
        "team": card.get("team"),
        "odds": card.get("odds"),
        "bookmaker": card.get("bookmaker"),
        "probability": card["probability"],
        "expected_value": card.get("expected_value"),
        "grade": card["grade"],
        "stake": 1.0,
    }


def _record_auto_bets(board: dict) -> int:
    """Indicações do dia ("Maior chance") viram apostas automáticas de 1 unidade (aba Automáticas)."""
    # A probabilidade gravada é a chance de acerto mostrada, para auditar as indicações pelo que prometeram.
    picks = [
        _bet_from_card(c) | {"probability": c["hit_probability"]}
        for c in board["cards"]
        if c.get("top_pick") and c.get("odds")
    ]
    return tracker.add_auto_bets(tracker_path(), picks, MAX_TOP_PICKS)


def _record_all_day_bets(board: dict) -> int:
    """Os demais palpites do dia (um lado por linha) vão para a aba Todos os palpites. Rodar depois das
    indicações, para não repetir uma delas."""
    cards = one_side_per_line(board["cards"])
    bets = [_bet_from_card(c) | {"probability": c["hit_probability"]} for c in cards]
    return tracker.add_all_day_bets(tracker_path(), bets)


@app.patch("/api/bets/{bet_id}")
def patch_bet(bet_id: int, body: BetPatch) -> dict:
    try:
        tracker.update_bet(tracker_path(), bet_id, closing_odds=body.closing_odds, kind=body.kind)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return {"id": bet_id}


@app.delete("/api/bets/{bet_id}", status_code=204)
def delete_bet(bet_id: int) -> None:
    tracker.delete_bet(tracker_path(), bet_id)


@app.post("/api/bets/settle")
def settle() -> dict:
    return {"settled": _settle_finished()}


@app.get("/api/bets/metrics")
def bet_metrics(kind: str | None = None, focus: str | None = None) -> dict:
    return clean(tracker.metrics(tracker.list_bets(tracker_path(), kind), focus))


# ---------------------------------------------------------------- desempenho dos modelos
@app.get("/api/model/performance")
def model_performance() -> dict:
    path = db_path()
    version = path.stat().st_mtime_ns if path.exists() else 0
    key = ("performance", str(path), version)
    report = _report_cache.get(key)
    if report is None:
        history = _history()
        before = (
            history.loc[history["game_date"].lt(pd.Timestamp(service.today_et()))]
            if not history.empty
            else history
        )
        props = calibration_report(probability_backtest(before, days=14))
        team = _team_metrics()
        report = clean(
            {
                "props": props,
                "prop_calibration": get_board()["data_status"].get("prop_calibration"),
                "team": team,
                "player_training": _latest_player_training(path),
                "roi_note": "ROI histórico exige odds históricas, que o projeto não tem. "
                "O ROI real é medido no Bet Tracker, a partir dos palpites registrados.",
            }
        )
        _report_cache.clear()
        _report_cache[key] = report
    return report


def _team_metrics() -> dict | None:
    from src.data import load_real_games
    from src.model import train_models

    try:
        games = load_real_games(db_path())
        games = games.loc[pd.to_datetime(games["game_date"]).dt.date < service.today_et()]
        metrics = train_models(games).metrics
    except (ValueError, KeyError):
        return None
    return {
        k: metrics[k]
        for k in ("accuracy", "log_loss", "brier_score", "margin_mae", "margin_sigma", "total_sigma")
        if k in metrics
    } | {"games": int(len(games))}


def _latest_player_training(path: Path) -> dict | None:
    import sqlite3
    from contextlib import closing

    if not path.exists():
        return None
    with closing(sqlite3.connect(path)) as connection:
        row = (
            connection.execute(
                "SELECT trained_at, n_games, metrics FROM model_training_log "
                "WHERE model_type='player' ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if connection.execute("SELECT 1 FROM sqlite_master WHERE name='model_training_log'").fetchone()
            else None
        )
    if row is None:
        return None
    return {"trained_at": row[0], "rows": row[1], "metrics": json.loads(row[2])}


# ---------------------------------------------------------------- odds
@app.post("/api/odds/refresh")
def refresh_odds() -> dict:
    """Consulta odds reais (gasta créditos da The Odds API) e recalcula o quadro."""
    keys = load_api_keys()
    if not keys.odds:
        raise HTTPException(
            409, "Chave da The Odds API não configurada (NBA_ODDS_API_KEY). Odds indisponíveis."
        )
    # Uma atualização por vez: duas simultâneas gastariam créditos em dobro e uma sobrescreveria a outra.
    if not _odds_lock.acquire(blocking=False):
        raise HTTPException(409, "Já há uma atualização de odds em andamento.")
    try:
        return _refresh_odds(keys)
    finally:
        _odds_lock.release()


def _refresh_odds(keys) -> dict:
    client = FeedClient(db_path(), keys)
    day = service.today_et()
    data = get_board(day)
    quotes: list[dict] = []
    errors: list[str] = []
    refreshed: set[str] = set()  # "game" (odds dos jogos) e game_key de cada consulta de props que deu certo
    try:
        quotes.extend(q for q in fetch_game_odds(client) if q["game_key"].startswith(day.isoformat()))
        refreshed.add("game")
    except ProviderError as error:
        errors.append(str(error))
    for game_row in data["games"]:
        if not game_row["open_for_bets"]:
            continue
        try:
            quotes.extend(fetch_prop_odds(client, game_row["game_key"]))
            refreshed.add(game_row["game_key"])
        except ProviderError as error:
            errors.append(f"{game_row['away']} @ {game_row['home']}: {error}")
    if refreshed:
        # Consulta que falhou não apaga o que já havia: as cotações antigas desse trecho ficam.
        key = f"odds_board:{day.isoformat()}"
        kept = [
            q
            for q in get_state(db_path(), key, []) or []
            if ("game" if q["kind"] == "game" else q["game_key"]) not in refreshed
        ]
        set_state(db_path(), key, kept + quotes)
        with connect_state(db_path()) as connection:  # ~1 MB por dia; o histórico fica em odds_snapshots
            connection.execute(
                "DELETE FROM sync_state WHERE key LIKE 'odds_board:%' AND key < ?",
                ("odds_board:" + (day - timedelta(days=7)).isoformat(),),
            )
    if quotes:
        tracker.save_odds_snapshot(tracker_path(), quotes)
    board = get_board(day, refresh=True)
    auto_bets = _record_auto_bets(board) if quotes else 0
    all_day_bets = _record_all_day_bets(board) if quotes else 0
    return {"quotes": len(quotes), "errors": errors, "auto_bets": auto_bets, "all_day_bets": all_day_bets}
