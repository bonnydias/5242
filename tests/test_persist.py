from datetime import date

from towerwatch import runner
from towerwatch.db import DB
from towerwatch.persist import export_history, import_history
from tests.test_runner import fake_airbnb, fake_bayut


def test_history_round_trip_through_csv(cfg, monkeypatch, tmp_path):
    monkeypatch.setattr(runner, "REGISTRY", {"airbnb": fake_airbnb, "bayut": fake_bayut})
    cfg["sources"]["bayut"].update(enabled=True, every_minutes=0)
    cfg["alerts"]["channels"]["console"] = True
    runner.run_check(cfg, today=date(2026, 12, 20))
    db = DB(cfg["storage"]["db_path"])
    files = export_history(db, tmp_path / "history")
    names = sorted(f.name for f in files)
    assert "alerts_sent.csv" in names and any(n.startswith("observations-") for n in names)

    fresh = DB(tmp_path / "fresh.db")              # what a new cloud machine starts with
    assert import_history(fresh, tmp_path / "history") > 0
    for table in ("observations", "listings", "alerts_sent", "source_status", "state"):
        a = db.query(f"SELECT COUNT(*) AS n FROM {table}")[0]["n"]
        b = fresh.query(f"SELECT COUNT(*) AS n FROM {table}")[0]["n"]
        assert a == b, table
    # numbers come back as numbers, so price history and dedupe keep working
    row = fresh.query("SELECT per_night_aed, nights FROM observations WHERE per_night_aed IS NOT NULL LIMIT 1")[0]
    assert isinstance(row["per_night_aed"], float) and isinstance(row["nights"], int)
    cfg["storage"]["db_path"] = str(tmp_path / "fresh.db")
    again = runner.run_check(cfg, today=date(2026, 12, 20)).to_dict()
    assert "deal" not in [x["kind"] for x in again["alerts_sent"]]   # yesterday's deal is not re-sent


def test_pruned_months_disappear(cfg, tmp_path):
    db = DB(cfg["storage"]["db_path"])
    db.conn.execute("INSERT INTO observations(observed_at, source, listing_id, kind) VALUES ('2026-01-05T00:00:00+00:00','x','1','yearly')")
    db.conn.commit()
    export_history(db, tmp_path / "h")
    assert (tmp_path / "h" / "observations-2026-01.csv").exists()
    db.conn.execute("DELETE FROM observations"); db.conn.commit()
    export_history(db, tmp_path / "h")
    assert not (tmp_path / "h" / "observations-2026-01.csv").exists()
