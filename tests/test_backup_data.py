from __future__ import annotations

import sqlite3
from datetime import date

from scripts import backup_data as module


def test_backup_copies_existing_databases_and_rotates(tmp_path, monkeypatch):
    monkeypatch.setenv("NBA_DATA_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("NBA_TRACKER_PATH", raising=False)
    monkeypatch.delenv("NBA_ML_DIR", raising=False)
    data = tmp_path / "home" / "data"
    data.mkdir(parents=True)
    with sqlite3.connect(data / "bet_tracker.sqlite") as connection:
        connection.execute("CREATE TABLE bets (id INTEGER)")
        connection.execute("INSERT INTO bets VALUES (1)")
    connection.close()
    dest = tmp_path / "bkp"
    for day in range(1, 5):
        assert module.run_backup(dest, keep=2, today=date(2026, 12, day)) == []

    assert sorted(p.name for p in dest.iterdir()) == ["2026-12-03", "2026-12-04"]
    copy = dest / "2026-12-04" / "bet_tracker.sqlite"
    with sqlite3.connect(copy) as connection:
        assert connection.execute("SELECT COUNT(*) FROM bets").fetchone() == (1,)
    connection.close()
    assert not (dest / "2026-12-04" / "predictions.sqlite").exists()  # banco ausente não é criado
