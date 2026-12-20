"""Price history as plain CSV files, so the daily cloud run can keep it in git cheaply.

Committing the SQLite file every day would add a full copy of it to the repository each time (about
1-2 GB a year). CSV text diffs well instead: observations go into one file per month, so a daily run
only changes the current month's file plus a few small tables.
"""
from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path

from .db import DB

SMALL_TABLES = {  # table -> ORDER BY, so files come out in a stable order (clean git diffs)
    "listings": "source, listing_id, kind",
    "source_status": "source",
    "alerts_sent": "key",
    "state": "key",
    "runs": "id",
}


def _columns(db: DB, table: str) -> list[str]:
    return [r["name"] for r in db.query(f"PRAGMA table_info({table})")]


def _write(path: Path, cols: list[str], rows) -> None:
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for r in rows:
            w.writerow(["" if r[c] is None else r[c] for c in cols])
    tmp.replace(path)


def export_history(db: DB, folder: str | Path) -> list[Path]:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for table, order in SMALL_TABLES.items():
        path = folder / f"{table}.csv"
        _write(path, _columns(db, table), db.query(f"SELECT * FROM {table} ORDER BY {order}"))
        written.append(path)
    cols = _columns(db, "observations")
    by_month = defaultdict(list)
    for r in db.query("SELECT * FROM observations ORDER BY id"):
        by_month[r["observed_at"][:7]].append(r)
    for month, rows in by_month.items():
        path = folder / f"observations-{month}.csv"
        _write(path, cols, rows)
        written.append(path)
    for old in folder.glob("observations-*.csv"):   # months that were pruned away
        if old not in written:
            old.unlink()
    return written


def import_history(db: DB, folder: str | Path) -> int:
    """Load CSV history into an empty database. Returns the number of rows loaded."""
    folder = Path(folder)
    n = 0
    files = [folder / f"{t}.csv" for t in SMALL_TABLES] + sorted(folder.glob("observations-*.csv"))
    for path in files:
        if not path.exists():
            continue
        table = "observations" if path.name.startswith("observations-") else path.stem
        with open(path, newline="", encoding="utf-8") as fh:
            reader = csv.reader(fh)
            cols = next(reader, None)
            if not cols:
                continue
            sql = f"INSERT OR REPLACE INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})"
            for row in reader:
                db.conn.execute(sql, [None if v == "" else v for v in row])
                n += 1
    db.conn.commit()
    return n
