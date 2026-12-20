"""SQLite storage: every price observation, listings, source health, alerts sent."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

from .models import Offer, SourceResult

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    summary_json TEXT
);
CREATE TABLE IF NOT EXISTS observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER,
    observed_at TEXT NOT NULL,
    source TEXT NOT NULL,
    listing_id TEXT NOT NULL,
    title TEXT,
    url TEXT,
    kind TEXT NOT NULL,
    checkin TEXT,
    checkout TEXT,
    nights INTEGER,
    price_total_aed REAL,
    per_night_aed REAL,
    base_per_night_aed REAL,
    fees_included INTEGER,
    bedrooms REAL,
    tower TEXT,
    lat REAL,
    lng REAL,
    match TEXT,
    match_reason TEXT
);
CREATE INDEX IF NOT EXISTS obs_listing ON observations(source, listing_id, kind, checkin);
CREATE INDEX IF NOT EXISTS obs_time ON observations(observed_at);
CREATE TABLE IF NOT EXISTS listings (
    source TEXT NOT NULL,
    listing_id TEXT NOT NULL,
    title TEXT,
    url TEXT,
    kind TEXT,
    tower TEXT,
    bedrooms REAL,
    match TEXT,
    first_seen TEXT,
    last_seen TEXT,
    last_price_aed REAL,
    PRIMARY KEY (source, listing_id, kind)
);
CREATE TABLE IF NOT EXISTS source_status (
    source TEXT PRIMARY KEY,
    last_run_at TEXT,
    last_ok_at TEXT,
    last_error TEXT,
    blocked INTEGER DEFAULT 0,
    consecutive_failures INTEGER DEFAULT 0,
    last_count INTEGER DEFAULT 0,
    failure_alert_sent INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS alerts_sent (
    key TEXT PRIMARY KEY,
    sent_at TEXT NOT NULL,
    price_aed REAL,
    message TEXT
);
CREATE TABLE IF NOT EXISTS state (
    key TEXT PRIMARY KEY,
    value TEXT
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class DB:
    def __init__(self, path: str | Path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path))
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    # ---- state -------------------------------------------------------
    def get_state(self, key: str, default: Any = None) -> Any:
        row = self.conn.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
        return json.loads(row["value"]) if row else default

    def set_state(self, key: str, value: Any) -> None:
        self.conn.execute("INSERT OR REPLACE INTO state(key, value) VALUES (?, ?)", (key, json.dumps(value)))
        self.conn.commit()

    # ---- runs --------------------------------------------------------
    def start_run(self) -> int:
        cur = self.conn.execute("INSERT INTO runs(started_at) VALUES (?)", (now_iso(),))
        self.conn.commit()
        return int(cur.lastrowid)

    def finish_run(self, run_id: int, summary: dict) -> None:
        self.conn.execute("UPDATE runs SET finished_at=?, summary_json=? WHERE id=?",
                          (now_iso(), json.dumps(summary), run_id))
        self.conn.commit()

    # ---- observations ------------------------------------------------
    def previous_best(self, offer: Offer) -> Optional[float]:
        """Lowest price this listing showed before, for the same dates (nightly) or kind (long-term)."""
        if offer.kind == "nightly":
            row = self.conn.execute(
                "SELECT MIN(per_night_aed) AS p FROM observations WHERE source=? AND listing_id=? AND kind=? "
                "AND IFNULL(checkin,'')=? AND IFNULL(nights,1)=?",
                (offer.source, str(offer.listing_id), offer.kind, offer.checkin or "", offer.nights or 1)).fetchone()
        else:
            row = self.conn.execute(
                "SELECT MIN(price_total_aed) AS p FROM observations WHERE source=? AND listing_id=? AND kind=? "
                "AND IFNULL(checkin,'')=?",
                (offer.source, str(offer.listing_id), offer.kind, offer.checkin or "")).fetchone()
        return row["p"] if row and row["p"] is not None else None

    def last_price(self, offer: Offer) -> Optional[float]:
        if offer.kind == "nightly":
            row = self.conn.execute(
                "SELECT per_night_aed AS p FROM observations WHERE source=? AND listing_id=? AND kind=? "
                "AND IFNULL(checkin,'')=? AND IFNULL(nights,1)=? ORDER BY id DESC LIMIT 1",
                (offer.source, str(offer.listing_id), offer.kind, offer.checkin or "", offer.nights or 1)).fetchone()
        else:
            row = self.conn.execute(
                "SELECT price_total_aed AS p FROM observations WHERE source=? AND listing_id=? AND kind=? "
                "ORDER BY id DESC LIMIT 1", (offer.source, str(offer.listing_id), offer.kind)).fetchone()
        return row["p"] if row else None

    def is_new_listing(self, offer: Offer) -> bool:
        row = self.conn.execute("SELECT 1 FROM listings WHERE source=? AND listing_id=? AND kind=?",
                                (offer.source, str(offer.listing_id), offer.kind)).fetchone()
        return row is None

    def record(self, run_id: int, offers: Iterable[Offer]) -> int:
        ts = now_iso()
        n = 0
        for o in offers:
            self.conn.execute(
                """INSERT INTO observations(run_id, observed_at, source, listing_id, title, url, kind, checkin, checkout,
                   nights, price_total_aed, per_night_aed, base_per_night_aed, fees_included, bedrooms, tower, lat, lng,
                   match, match_reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (run_id, ts, o.source, str(o.listing_id), o.title, o.url, o.kind, o.checkin, o.checkout, o.nights,
                 o.price_total_aed, o.per_night_aed, o.base_per_night_aed,
                 None if o.fees_included is None else int(o.fees_included), o.bedrooms, o.tower, o.lat, o.lng,
                 o.match, o.match_reason))
            self.conn.execute(
                """INSERT INTO listings(source, listing_id, title, url, kind, tower, bedrooms, match, first_seen, last_seen,
                   last_price_aed) VALUES (?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(source, listing_id, kind) DO UPDATE SET title=excluded.title, url=excluded.url,
                   tower=COALESCE(excluded.tower, listings.tower), bedrooms=COALESCE(excluded.bedrooms, listings.bedrooms),
                   match=excluded.match, last_seen=excluded.last_seen, last_price_aed=excluded.last_price_aed""",
                (o.source, str(o.listing_id), o.title, o.url, o.kind, o.tower, o.bedrooms, o.match, ts, ts,
                 o.per_night_aed if o.kind == "nightly" else o.price_total_aed))
            n += 1
        self.conn.commit()
        return n

    # ---- source health -----------------------------------------------
    def update_source_status(self, res: SourceResult) -> dict:
        ts = now_iso()
        row = self.conn.execute("SELECT * FROM source_status WHERE source=?", (res.source,)).fetchone()
        fails = (row["consecutive_failures"] if row else 0)
        alert_sent = (row["failure_alert_sent"] if row else 0)
        if res.ok:
            fails, alert_sent = 0, 0
            self.conn.execute(
                """INSERT INTO source_status(source, last_run_at, last_ok_at, last_error, blocked, consecutive_failures,
                   last_count, failure_alert_sent) VALUES (?,?,?,?,?,?,?,?)
                   ON CONFLICT(source) DO UPDATE SET last_run_at=excluded.last_run_at, last_ok_at=excluded.last_ok_at,
                   last_error='', blocked=0, consecutive_failures=0, last_count=excluded.last_count, failure_alert_sent=0""",
                (res.source, ts, ts, "", 0, 0, len(res.offers), 0))
        else:
            fails += 1
            self.conn.execute(
                """INSERT INTO source_status(source, last_run_at, last_ok_at, last_error, blocked, consecutive_failures,
                   last_count, failure_alert_sent) VALUES (?,?,?,?,?,?,?,?)
                   ON CONFLICT(source) DO UPDATE SET last_run_at=excluded.last_run_at, last_error=excluded.last_error,
                   blocked=excluded.blocked, consecutive_failures=excluded.consecutive_failures, last_count=0""",
                (res.source, ts, None, res.error[:500], int(res.blocked), fails, 0, alert_sent))
        self.conn.commit()
        return {"consecutive_failures": fails, "failure_alert_sent": alert_sent}

    def mark_failure_alert_sent(self, source: str) -> None:
        self.conn.execute("UPDATE source_status SET failure_alert_sent=1 WHERE source=?", (source,))
        self.conn.commit()

    def source_statuses(self) -> list[sqlite3.Row]:
        return list(self.conn.execute("SELECT * FROM source_status ORDER BY source"))

    # ---- alerts -----------------------------------------------------
    def alert_record(self, key: str) -> Optional[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM alerts_sent WHERE key=?", (key,)).fetchone()

    def save_alert(self, key: str, price: float, message: str) -> None:
        self.conn.execute("INSERT OR REPLACE INTO alerts_sent(key, sent_at, price_aed, message) VALUES (?,?,?,?)",
                          (key, now_iso(), price, message))
        self.conn.commit()

    def prune(self, keep_days: int) -> int:
        """Drop observations older than keep_days (the history otherwise grows ~1 GB a year)."""
        if not keep_days or keep_days <= 0:
            return 0
        cutoff = (datetime.now(timezone.utc) - timedelta(days=int(keep_days))).isoformat()
        cur = self.conn.execute("DELETE FROM observations WHERE observed_at < ?", (cutoff,))
        self.conn.execute("DELETE FROM runs WHERE started_at < ?", (cutoff,))
        self.conn.commit()
        return cur.rowcount or 0

    # ---- queries for reports ---------------------------------------
    def query(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        return list(self.conn.execute(sql, params))
