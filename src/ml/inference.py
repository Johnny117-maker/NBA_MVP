"""Projeções de produção para os jogos do dia, só nos mercados com modelo aprovado no registro.

Repete exatamente a política validada no walk-forward: treina todos os algoritmos com o histórico
anterior às últimas `VALIDATION_ROWS` linhas, escolhe pelo erro nessas linhas, ajusta ali a
distribuição e a calibração, e prevê os jogos de hoje. Nenhum dado do dia entra no treino.

Os ids da ESPN (histórico do modelo) e da NBA (board) são diferentes: a ligação é por nome
normalizado + time, com o nome sozinho como alternativa quando ele é único. Quem não liga fica no
método atual, e a contagem aparece no relatório.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from collections.abc import Iterable
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from ..betting.service import ML_STATE_PREFIX as STATE_PREFIX
from ..entity_ids import normalized_name
from ..live_types import EASTERN, LiveGame
from . import calibration as cal
from . import tracking
from .features import REPORT_FEATURES, SHADOW_FEATURES, build_features, production_features
from .models import LEARNERS, fit_predict
from .registry import cluster_bootstrap, production_model
from .walkforward import VALIDATION_ROWS

GRID_PADDING = 12  # linhas de meio ponto até ~3× a média + 12
# 2º estágio, nas linhas reais da casa: mínimo de pares liquidados e fração final das datas de teste.
RECAL_MIN, RECAL_HOLDOUT, RECAL_MIN_DATES = 300, 0.3, 5
# Em sombra: calibra também a esta distância da linha, para cima e para baixo (1 nos outros mercados).
SHADOW_LINE_GAP = {"pts": 5, "pra": 5, "reb": 2, "ast": 2}
_started: set[tuple[str, str]] = set()
_started_lock = threading.Lock()


def espn_season(game: LiveGame) -> int:
    return int(game.season[:4]) + 1  # "2026-27" → 2027, como no arquivo da ESPN


def future_rows(boxes: pd.DataFrame, games: Iterable[LiveGame], day: date) -> pd.DataFrame:
    """Uma linha por jogador provável de cada jogo do dia, sem estatísticas (é o que se quer prever).

    Elenco = quem atuou pelo time na temporada, pelo último registro de cada jogador.
    """
    rows = []
    for index, game in enumerate(games, start=1):
        season = espn_season(game)
        current = boxes.loc[boxes["season"].eq(season)]
        latest = current.sort_values(["game_date", "game_id"]).groupby("player_id").tail(1)
        for team, opponent, home in ((game.home, game.away, 1), (game.away, game.home, 0)):
            for player in latest.loc[latest["team"].eq(team)].itertuples():
                rows.append(
                    {
                        "game_id": -index,
                        "season": season,
                        "season_type": 2 if game.regular_season else 3,
                        "player_id": player.player_id,
                        "player_name": player.player_name,
                        "position": player.position,
                        "game_date": pd.Timestamp(day),
                        "team": team,
                        "opponent": opponent,
                        "home": home,
                        "starter": np.nan,
                        "playoffs": 0 if game.regular_season else 1,
                        "minutes": np.nan,
                        "played": True,
                        "reason": "",
                        "tipoff": _eastern(game.kickoff),
                    }
                )
    return pd.DataFrame(rows)


def _eastern(moment: str | None) -> pd.Timestamp:
    """Horário UTC do placar → leste dos EUA sem fuso (o relógio do boletim oficial); NaT sem horário."""
    stamp = pd.to_datetime(moment, utc=True, errors="coerce")
    return pd.NaT if pd.isna(stamp) else stamp.tz_convert(EASTERN).tz_localize(None)


def stale_teams(boxes: pd.DataFrame, history: pd.DataFrame, teams: Iterable[str], day: date) -> set[str]:
    """Times cujo último jogo no `nba.db` ainda não chegou ao arquivo da ESPN."""
    cut = pd.Timestamp(day)
    stale = set()
    for team in teams:
        nba = history.loc[history["team"].eq(team) & history["game_date"].lt(cut), "game_date"].max()
        espn = boxes.loc[boxes["team"].eq(team) & boxes["game_date"].lt(cut), "game_date"].max()
        if pd.notna(nba) and (pd.isna(espn) or espn < nba):
            stale.add(team)
    return stale


def link_players(espn: pd.DataFrame, history: pd.DataFrame, day: date) -> dict[int, int]:
    """id ESPN → id NBA, por nome normalizado + time; nome sozinho só quando único."""
    recent = history.loc[history["game_date"].lt(pd.Timestamp(day))]
    recent = recent.sort_values("game_date").groupby("player_id").tail(1)
    names = recent.assign(key=recent["player_name"].map(normalized_name))
    by_team = {(r.key, r.team): int(r.player_id) for r in names.itertuples()}
    counts = names["key"].value_counts()
    by_name = {r.key: int(r.player_id) for r in names.itertuples() if counts[r.key] == 1}
    espn = espn.drop_duplicates("player_id").assign(
        key=lambda f: f["player_name"].astype(str).map(normalized_name)
    )
    espn_counts = espn["key"].value_counts()
    out = {}
    for row in espn.itertuples():
        # Só o nome, sem o time, só vale se for único dos dois lados (novato homônimo de veterano).
        fallback = by_name.get(row.key) if espn_counts[row.key] == 1 else None
        nba_id = by_team.get((row.key, row.team), fallback)
        if nba_id is not None:
            out[int(row.player_id)] = nba_id
    return out


def _code_fingerprint() -> bytes:
    """Variáveis, algoritmos, seleção e calibração vêm do código: mudá-los muda o ajuste com os mesmos dados.

    shortcut: versões de scikit-learn/xgboost não entram; incluir se atualizar bibliotecas virar rotina.
    """
    from . import calibration, features, models, walkforward

    modules = (models, calibration, features, walkforward)
    try:
        return (
            b"".join(Path(m.__file__).read_bytes() for m in modules if m.__file__)
            + Path(__file__).read_bytes()
        )
    except OSError:  # executável sem os .py: só os dados entram na impressão digital
        return b""


def fit_fingerprint(
    rows: pd.DataFrame, columns: list[str], stat: str, recalibration: dict | None = None
) -> str:
    """Identifica o ajuste do dia: as sementes são fixas, então mesmos dados + mesmo código = mesmo modelo.
    A recalibração nas linhas reais só entra quando aplicada (sem ela, as probabilidades não mudam)."""
    digest = hashlib.sha256(_code_fingerprint())
    data = rows[["game_id", "player_id", "game_date", stat, f"ref_{stat}", *columns]]  # ref: calibração
    digest.update(pd.util.hash_pandas_object(data, index=False).to_numpy().tobytes())
    if recalibration and recalibration["applied"]:
        digest.update(f"{recalibration['n']}|{recalibration['last_date']}|{recalibration['method']}".encode())
    return digest.hexdigest()[:12]


def real_line_sample(predictions: pd.DataFrame | None, market: str, day: date) -> pd.DataFrame:
    """Previsões liquidadas do motor nas linhas cotadas da casa, antes do dia projetado: uma por
    seleção (a última antes do início do jogo), com a P(over) do modelo e o que aconteceu."""
    if predictions is None or predictions.empty:
        return pd.DataFrame(columns=["game_key", "game_date", "p_over", "fair_over", "over"])
    rows = predictions.loc[
        predictions["market"].eq(market)
        & predictions["model"].astype(str).str.startswith("ml-")
        & predictions["odds"].gt(1)
        & predictions["outcome"].isin(["WIN", "LOSS"])
        & predictions["game_date"].lt(day.isoformat())  # nada do próprio dia nem do futuro
    ]
    tipoff = pd.to_datetime(rows["tipoff"], utc=True, errors="coerce")
    rows = tracking.latest_selections(
        rows.loc[tipoff.isna() | pd.to_datetime(rows["created_at"], utc=True).lt(tipoff)]
    )
    # Antes da recalibração (raw_probability); registros antigos do motor só têm a servida, que era a mesma.
    base = pd.to_numeric(rows["raw_probability"]).fillna(rows["probability"]).to_numpy(float)
    over_side = rows["side"].eq("Over").to_numpy()
    won = rows["outcome"].eq("WIN").to_numpy()
    fair = pd.to_numeric(rows["features"].map(lambda f: json.loads(f).get("fair_probability"))).to_numpy(
        float
    )
    return pd.DataFrame(
        {
            "game_key": rows["game_key"].to_numpy(),
            "game_date": rows["game_date"].to_numpy(),
            "p_over": np.where(over_side, base, 1 - base),
            "fair_over": np.where(over_side, fair, 1 - fair),
            "over": np.where(over_side, won, ~won).astype(float),
        }
    ).sort_values("game_date", kind="stable")


def fit_recalibration(sample: pd.DataFrame) -> tuple[cal.Calibrator | None, dict]:
    """2º estágio: P(over) do modelo → resultado real nas linhas da casa. Só vale com `RECAL_MIN` pares em
    `RECAL_MIN_DATES` datas e se melhorar o Brier nas datas mais recentes (ajustando só nas anteriores) além
    do que a sorte explica: IC 95% do ganho pareado acima de zero, reamostrando jogos inteiros (linhas do
    mesmo jogo acertam e erram juntas; contá-las como independentes encolhia o erro em até 1,8 vez)."""
    dates = sorted(sample["game_date"].unique())
    info: dict = {
        "n": len(sample),
        "dates": len(dates),
        "last_date": dates[-1] if dates else None,
        "applied": False,
        "method": None,
        "brier_before": None,
        "brier_after": None,
    }
    if len(sample) < RECAL_MIN or len(dates) < RECAL_MIN_DATES:
        reason = f"Menos de {RECAL_MIN} linhas reais liquidadas ou de {RECAL_MIN_DATES} datas"
        return None, info | {"reason": reason}
    test = sample["game_date"].isin(dates[-max(1, round(len(dates) * RECAL_HOLDOUT)) :]).to_numpy()
    p, y = sample["p_over"].to_numpy(float), sample["over"].to_numpy(float)
    calibrator, _ = cal.choose_calibrator(p[~test], y[~test])
    before, after = cal.brier(p[test], y[test]), cal.brier(calibrator.predict(p[test]), y[test])
    info |= {
        "method": calibrator.method,
        "test_n": int(test.sum()),
        "brier_before": before,
        "brier_after": after,
    }
    gain = (p[test] - y[test]) ** 2 - (calibrator.predict(p[test]) - y[test]) ** 2
    low, _ = cluster_bootstrap(gain, sample.loc[test, "game_key"].to_numpy())
    if calibrator.method == "identity" or low <= 0:
        return None, info | {"reason": "Não melhorou o Brier nas datas mais recentes além da sorte"}
    return cal.Calibrator(calibrator.method).fit(p, y), info | {"applied": True}


def fit_market_weight(sample: pd.DataFrame) -> float | None:
    """Em sombra: peso do modelo na mistura com o mercado sem margem, ajustado nas linhas reais liquidadas."""
    sample = sample.dropna(subset=["fair_over"])
    if len(sample) < RECAL_MIN or sample["game_date"].nunique() < RECAL_MIN_DATES:
        return None
    return cal.fit_blend_weight(*(sample[c].to_numpy(float) for c in ("p_over", "fair_over", "over")))


def _fit_policy(
    rows: pd.DataFrame,
    future: pd.DataFrame,
    columns: list[str],
    stat: str,
    learners: Iterable[str] | None = None,
    shadow: bool = False,
) -> dict:
    """Seleção por validação, distribuição e calibração, como em `walkforward.run_market`.

    `shadow`: chances com a dispersão por projeção (pontos) e calibração em três linhas por jogador."""
    val, train = rows.tail(VALIDATION_ROWS), rows.iloc[:-VALIDATION_ROWS]
    y_val = val[stat].to_numpy(float)
    preds = {name: fit_predict(name, train, [val, future], columns, stat) for name in learners or LEARNERS}
    val_mae = {name: float(np.mean(np.abs(p[0] - y_val))) for name, p in preds.items()}
    selected = min(val_mae, key=lambda name: val_mae[name])
    mean_val, mean_future = preds[selected]
    dist = cal.choose_distribution(mean_val, y_val)
    # Só a faixa de pontos: com uma dispersão única, a de quem projeta 25+ cobria 98% dos jogos em vez de 80%.
    # As chances seguem com `dist`: trocá-la também nelas não melhorou o Brier nas linhas reais das casas.
    spread = cal.fit_sized_negbin(mean_val, y_val) if stat == "pts" else dist
    chance, gap = (spread, SHADOW_LINE_GAP.get(stat, 1)) if shadow else (dist, 0)
    center = np.floor(val[f"ref_{stat}"].to_numpy()) + 0.5
    # Linhas do mesmo jogador lado a lado: a escolha do calibrador divide a validação ao meio no tempo.
    lines_val = np.stack([np.maximum(center + o, 0.5) for o in sorted({-gap, 0, gap})], axis=1)
    p_val = [cal.over_probability(chance, mean_val, line) for line in lines_val.T]
    calibrator, _ = cal.choose_calibrator(
        np.stack(p_val, axis=1).ravel(), (y_val[:, None] > lines_val).ravel().astype(float)
    )
    return {
        "selected": selected,
        "validation_mae": val_mae[selected],
        "distribution": {k: v for k, v in dist.items() if k != "scores"},
        "calibrator": calibrator.method,
        "mean": mean_future,
        "over": lambda mean, lines: calibrator.predict(cal.over_probability(chance, mean, lines)),
        "range_over": lambda mean, lines: cal.over_probability(spread, mean, lines),
        "train_period": [
            train["game_date"].min().date().isoformat(),
            train["game_date"].max().date().isoformat(),
        ],
    }


def _projection(policy: dict, mean: float) -> dict:
    """Média, intervalo 10–90% e P(over) calibrada para as linhas 0,5; 1,5; … (índice = parte inteira)."""
    size = int(np.ceil(mean * 3)) + GRID_PADDING
    lines = np.arange(size) + 0.5
    means = np.full(size, mean)
    cdf = 1 - policy["range_over"](means, lines)  # P(X ≤ k)
    low = int(np.argmax(cdf >= 0.1)) if (cdf >= 0.1).any() else 0
    high = int(np.argmax(cdf >= 0.9)) if (cdf >= 0.9).any() else size - 1
    over = np.clip(policy["over"](means, lines), 0.001, 0.999)
    item: dict = {"mean": float(mean), "low": float(low), "high": float(high)}
    if policy.get("recalibration") is not None:  # guarda a de 1º estágio: é a entrada do ajuste de amanhã
        item["base_over"] = [round(float(p), 4) for p in over]
        over = np.clip(policy["recalibration"].predict(over), 0.001, 0.999)
    return item | {"over": [round(float(p), 4) for p in over]}


def project_day(
    boxes: pd.DataFrame,
    history: pd.DataFrame,
    games: list[LiveGame],
    day: date,
    registry_path: str | Path,
    markets: Iterable[str],
    predictions: pd.DataFrame | None = None,
    injury_report: pd.DataFrame | None = None,
) -> dict:
    """Projeções do dia por (id NBA, mercado) e um relatório do que ficou de fora e por quê.
    `predictions`: memória de previsões (`tracking.load_predictions`), para recalibrar nas linhas reais.
    `injury_report`: versões do boletim oficial (acervo + as baixadas hoje), para `REPORT_FEATURES`."""
    approved = {m: model for m in markets if (model := production_model(registry_path, m))}
    report: dict = {
        "day": day.isoformat(),
        "markets": {},
        "players": {},
        "skipped_games": {},
        "skipped_markets": {},
    }
    if not approved or not games or boxes.empty:
        report["reason"] = "Nenhum modelo aprovado" if not approved else "Sem jogos ou sem histórico"
        return report
    teams = {t for g in games for t in (g.home, g.away)}
    stale = stale_teams(boxes, history, teams, day)
    usable = [g for g in games if not {g.home, g.away} & stale]
    for game in games:
        if game not in usable:
            report["skipped_games"][game.key] = "Histórico da ESPN ainda sem o último jogo de " + ", ".join(
                sorted({game.home, game.away} & stale)
            )
    future = future_rows(boxes.loc[boxes["game_date"].lt(pd.Timestamp(day))], usable, day)
    if future.empty:
        return report
    frame, features = build_features(
        pd.concat([boxes.loc[boxes["game_date"].lt(pd.Timestamp(day))], future], ignore_index=True),
        injury_report,
    )
    features = production_features(features)
    upcoming = frame.loc[frame["game_id"].lt(0)]
    links = link_players(upcoming, history, day)
    report["linked"] = len(links)
    report["unlinked"] = sorted(
        set(upcoming["player_name"]) - set(upcoming.loc[upcoming["player_id"].isin(links), "player_name"])
    )
    for market, model in approved.items():
        rows = frame.loc[
            frame["game_id"].ge(0) & frame[f"cur_ok_{market}"].astype(bool) & frame[market].notna()
        ].sort_values("game_date")
        targets = upcoming.loc[upcoming[f"cur_ok_{market}"].astype(bool) & upcoming["player_id"].isin(links)]
        if len(rows) < VALIDATION_ROWS * 3 or targets.empty:
            continue
        # Variáveis: as do modelo em produção (o rollback as restaura). Algoritmos e parâmetros: do código.
        columns = list(model["features"])
        if missing := sorted(set(columns) - set(frame.columns)):
            report["skipped_markets"][market] = (
                "Variáveis do modelo não existem mais no código: " + ", ".join(missing)
            )
            continue
        policy = _fit_policy(rows, targets, columns, market)
        sample = real_line_sample(predictions, market, day)
        policy["recalibration"], recalibration = fit_recalibration(sample)
        # Jogo ainda sem o boletim oficial: o modelo que conta com ele erra 2,7% mais em pontos do que o
        # mesmo algoritmo treinado sem essas variáveis.
        report_columns = [c for c in REPORT_FEATURES if c in columns]
        blind = targets[report_columns].isna().any(axis=1).to_numpy()
        fits = [(policy, ~blind, policy["mean"][~blind])]
        if blind.any():
            others = [c for c in columns if c not in report_columns]
            without = _fit_policy(rows, targets.loc[blind], others, market, [policy["selected"]])
            without["recalibration"] = policy["recalibration"]
            fits.append((without, blind, without["mean"]))
        # Em sombra: gravada ao lado da chance servida, para comparar nas linhas reais. Nenhum palpite a usa.
        shadow_mean, shadow = pd.Series(dtype=float), None
        known = targets.loc[targets[list(SHADOW_FEATURES)].notna().all(axis=1)]
        if not known.empty:
            wider = [*columns, *SHADOW_FEATURES]
            shadow = _fit_policy(rows, known, wider, market, [policy["selected"]], shadow=True)
            shadow_mean = pd.Series(shadow["mean"], index=known.index)
        report["markets"][market] = {
            "model_id": model["id"],
            "version": model["version"],
            "fit": fit_fingerprint(rows, columns, market, recalibration),
            "selected": policy["selected"],
            "distribution": policy["distribution"],
            "calibrator": policy["calibrator"],
            "recalibration": recalibration,
            "without_injury_report": int(blind.sum()),
            "market_weight": fit_market_weight(sample),
            "features": columns,
            "validation_mae": policy["validation_mae"],
            "train_period": policy["train_period"],
            "test": {
                k: model["gates"][k]
                for k in ("improvement", "test_rows", "folds", "fold_wins", "mae_candidate", "mae_current")
            }
            | {
                "brier": model["gates"]["probability"]["brier_candidate"],
                "ece": model["gates"]["probability"]["ece_candidate"],
            },
        }
        for fitted, mask, means in fits:
            group = targets.loc[mask]
            for row, player_id, team, mean in zip(
                group.index, group["player_id"], group["team"], means, strict=True
            ):
                if np.isfinite(mean):
                    # Jogador trocado ainda sem jogo pelo time novo foi projetado no time antigo.
                    key = f"{links[int(player_id)]}|{market}"
                    report["players"][key] = _projection(fitted, float(mean)) | {
                        "team": team,
                        "injury_report": fitted is policy,
                    }
                    if shadow and np.isfinite(other := shadow_mean.get(row, np.nan)):
                        item = report["players"][key]
                        lines = np.arange(len(item["over"])) + 0.5
                        over = np.clip(shadow["over"](np.full(len(lines), other), lines), 0.001, 0.999)
                        item["shadow_over"] = [round(float(p), 4) for p in over]
    return report


def lookup(
    state: dict | None, player_id: int, market: str, line: float, team: str | None = None
) -> dict | None:
    """Projeção do modelo para uma linha de meio ponto. Linha inteira, fora da grade ou de outro time
    (jogador trocado, projetado pelo elenco antigo da ESPN): método atual."""
    if not state:
        return None
    item = (state.get("players") or {}).get(f"{player_id}|{market}")
    if item is None or line != np.floor(line) + 0.5 or int(line) >= len(item["over"]):
        return None
    if team is not None and item.get("team") not in (None, team):
        return None
    over = item["over"][int(line)]
    base = item["base_over"][int(line)] if "base_over" in item else over
    return {
        "mean": item["mean"],
        "low": item["low"],
        "high": item["high"],
        "over": over,
        "under": 1 - over,
        "base_over": base,  # antes da recalibração nas linhas reais
        "injury_report": item.get("injury_report", True),
        "shadow_over": item["shadow_over"][int(line)] if "shadow_over" in item else None,
    }


def run_projections(db_path: str | Path, day: date, download: bool = True) -> dict:
    """Baixa o box score da temporada, projeta os jogos do dia e grava no estado do banco."""
    from ..betting.markets import PROP_MARKETS
    from ..betting.service import load_context
    from ..live_store import connect_state, read_live_games, set_state
    from ..official_injuries import fetch_latest, load_reports
    from . import ml_dir
    from .dataset import REPORT_TAG, download_player_boxes, load_injury_reports, load_player_boxes

    registry_path = ml_dir() / "registry.sqlite"
    games = read_live_games(db_path, day.isoformat())
    if not any(production_model(registry_path, market) for market in PROP_MARKETS):
        games = []  # sem modelo aprovado (ex.: runner do GitHub, sem data/ml): nada a baixar nem treinar
    if download and games:
        season = espn_season(games[0])
        download_player_boxes(
            db_path, last_year=season
        )  # desde FIRST_YEAR; arquivos conferidos ficam em cache
        try:
            download_player_boxes(db_path, last_year=season, tag=REPORT_TAG)
        except Exception:  # sem o acervo do boletim, as variáveis dele ficam vazias; o dia segue
            logging.getLogger(__name__).warning("Acervo do boletim oficial indisponível", exc_info=True)
    injury_report = None
    if games:
        # Às 07:00/12:00 BRT a última versão é anterior ao corte do treino (17:00 ET ou 1 h antes do jogo)
        # e a projeção usa a que existe; a rodada das 19:15 BRT (scripts/schedule_daily_update.ps1) já
        # encontra a versão das 17:00 ET publicada.
        try:
            if download:
                fetch_latest(db_path)
            stored = load_reports(db_path)
            archive = load_injury_reports(db_path)
            # A mesma versão pode estar nas duas fontes: vale a baixada aqui, sem somar duas vezes.
            archive = archive.loc[~archive["report_datetime"].isin(stored["report_datetime"])]
            parts = [f for f in (archive, stored) if not f.empty]
            injury_report = pd.concat(parts, ignore_index=True) if parts else None
        except Exception:  # boletim fora do ar ou ilegível: variáveis vazias, projeção segue
            logging.getLogger(__name__).warning("Boletim oficial de lesões indisponível", exc_info=True)
    report = project_day(
        load_player_boxes(db_path),
        load_context(db_path)["history"],
        games,
        day,
        registry_path,
        PROP_MARKETS,
        tracking.load_predictions(tracking.database_predictions_path(db_path)) if games else None,
        injury_report,
    )
    set_state(db_path, STATE_PREFIX + day.isoformat(), report)
    with connect_state(db_path) as connection:  # ~1 MB por dia: só o dia atual é útil ao board
        connection.execute(
            "DELETE FROM sync_state WHERE key LIKE ? AND key < ?",
            (STATE_PREFIX + "%", STATE_PREFIX + day.isoformat()),
        )
    return {k: v for k, v in report.items() if k != "players"} | {"projections": len(report["players"])}


def ensure_projections(db_path: str | Path, day: date) -> bool:
    """Dispara `run_projections` em segundo plano se o dia ainda não tem projeção. True = disparou.

    shortcut: uma tentativa por dia e por processo; se falhar (rede), só tenta de novo ao reiniciar a API.
    """
    from ..live_store import get_state
    from ..season_sync import auto_sync_enabled

    if not auto_sync_enabled():
        return False
    key = (str(Path(db_path).resolve()), day.isoformat())
    with _started_lock:
        if key in _started or get_state(db_path, STATE_PREFIX + day.isoformat(), None) is not None:
            return False
        _started.add(key)

    def run() -> None:
        try:
            result = run_projections(db_path, day)
            logging.getLogger(__name__).info("Projeções do motor de %s: %s", day, result)
        except Exception:  # thread de fundo: registra e deixa o board no método atual
            logging.getLogger(__name__).exception("Falha nas projeções do motor de %s", day)

    threading.Thread(target=run, name="ml-projections", daemon=True).start()
    return True
