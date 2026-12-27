import sqlite3
from contextlib import closing

import pandas as pd

from scripts.recheck_picks import add_context, main_lines, recorded_bets, recorded_cuts

DAY = "2026-12-27"


def _predictions(path):
    quote = {"game": f"{DAY}:ATL:BOS", "tip": f"{DAY}T20:00:00+00:00"}
    rows = [  # criado em, tipo, jogador, mercado, lado, linha, odd, chance da casa
        (f"{DAY}T12:00:00+00:00", "player", 1, "pts", "Over", 20.5, 1.90, 0.50),  # linha principal
        (f"{DAY}T12:00:00+00:00", "player", 1, "pts", "Over", 15.5, 1.30, 0.72),  # alternativa
        (f"{DAY}T15:00:00+00:00", "player", 1, "pts", "Over", 20.5, 2.50, 0.50),  # cotação posterior
        (f"{DAY}T21:00:00+00:00", "player", 1, "reb", "Over", 5.5, 1.90, 0.50),  # jogo já começou
        (f"{DAY}T12:00:00+00:00", "player", 1, "pra", "Over", 30.5, 1.90, 0.50),  # entrou depois dos cortes
        (f"{DAY}T12:00:00+00:00", "game", None, "spread", "cover", -8.5, 1.91, None),
    ]
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(
            "CREATE TABLE predictions (id INTEGER PRIMARY KEY, created_at, tipoff, game_date, game_key, "
            "bet_type, player_id, team, opponent, market, side, line, odds, features)"
        )
        connection.execute("CREATE TABLE prediction_results (prediction_id, outcome)")
        for i, (at, kind, player, market, side, line, odds, fair) in enumerate(rows):
            features = "{}" if fair is None else f'{{"fair_probability": {fair}}}'
            connection.execute(
                "INSERT INTO predictions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    i,
                    at,
                    quote["tip"],
                    DAY,
                    quote["game"],
                    kind,
                    player,
                    "ATL",
                    "BOS",
                    market,
                    side,
                    line,
                    odds,
                )
                + (features,),
            )
            connection.execute("INSERT INTO prediction_results VALUES (?, 'WIN')", (i,))


def test_main_line_is_the_first_pregame_quote_closest_to_even(tmp_path):
    path = tmp_path / "predictions.sqlite"
    _predictions(path)
    lines, spread = main_lines(path, DAY, DAY)
    assert lines[["market", "line", "odds"]].to_numpy().tolist() == [["pts", 20.5, 1.90]]
    assert spread.to_dict() == {f"{DAY}:ATL:BOS": 8.5}


def _box(day, player, points, team="ATL", opponent="BOS"):
    return {
        "game_id": f"{day}{team}",
        "game_date": day,
        "player_id": player,
        "player_name": f"Nome Jogador{player}",
        "team": team,
        "opponent": opponent,
        "minutes": 30.0,
        "pts": points,
        **dict.fromkeys(["reb", "ast", "fga", "fta", "tov", "oreb"], 5),
    }


def test_context_uses_only_what_was_known_before_the_quote(tmp_path):
    path = tmp_path / "predictions.sqlite"
    _predictions(path)
    lines, _ = main_lines(path, DAY, DAY)
    past = [_box(f"2026-12-{d:02d}", p, 25 if p == 1 else 10) for d in range(1, 9) for p in (1, 2)]
    past += [_box(f"2026-12-{d:02d}", 3, 10, "BOS", "ATL") for d in range(1, 9)]
    today = [_box(DAY, 1, 0), _box(DAY, 2, 90)]  # resultado do próprio dia não pode entrar
    out = {"game_date": DAY, "player": "Jogador2, Nome", "status": "Out"}
    before = pd.DataFrame([out | {"report_datetime": f"{DAY}T06:00:00"}])  # 6h ET < cotação (7h ET)
    after = pd.DataFrame([out | {"report_datetime": f"{DAY}T08:00:00"}])

    row = add_context(lines, pd.DataFrame(past + today), before).iloc[0]
    assert (row["ppg"], row["scorer_rank"], row["last10"], row["starter_out"]) == (25, 1, 1, True)
    assert not add_context(lines, pd.DataFrame(past + today), after).iloc[0]["starter_out"]


def test_recorded_cuts_split_automatic_bets_by_break_even(tmp_path):
    path = tmp_path / "bet_tracker.sqlite"
    columns = "origin, game_date, game_key, bet_type, market, side, odds, probability, status, profit, stake"
    base = (DAY, "g", "player", "pts")
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(f"CREATE TABLE bets ({columns})")
        connection.executemany(
            f"INSERT INTO bets ({columns}) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            [
                ("auto", *base, "Under", 1.5, 0.7, "ganha", 0.5, 1),
                ("auto_todas", *base, "Under", 1.9, 0.6, "ganha", 0.9, 1),
                ("auto_todas", *base, "Over", 1.5, 0.6, "perdida", -1, 1),
                ("auto_todas", *base, "Over", 1.5, 0.6, "pendente", None, 1),
                ("manual", *base, "Over", 1.5, 0.6, "ganha", 0.5, 1),
                ("auto", "2026-12-26", "h", "player", "pts", "Under", 1.5, 0.7, "ganha", 0.5, 1),
            ],
        )
    counts = {row["corte"]: row["n"] for row in recorded_cuts(recorded_bets(path, DAY, "9999-12-31"))}
    assert counts == {
        "Indicações do dia": 1,
        "Todos: acima do empate": 1,
        "Todos: abaixo do empate": 1,
        "Todos: Under": 1,
        "Todos: Over": 1,
        "Under de pontos acima do empate": 1,
    }
