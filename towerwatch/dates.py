"""Which check-in dates to price on this run.

Checking 60 dates on every site every 20 minutes would get the bot blocked. Instead each run checks
the next few nights (last-minute drops are where sub-400 deals usually appear) plus a rotating slice
of the rest of the window, so the whole window is covered every few runs.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Optional


def plan_dates(today: date, lookahead_days: int, always_next: int, rotating: int,
               cursor: int) -> tuple[list[date], int]:
    """Return (check-in dates for this run, next cursor)."""
    always = [today + timedelta(days=i) for i in range(min(always_next, lookahead_days))]
    rest = [today + timedelta(days=i) for i in range(len(always), lookahead_days)]
    picked: list[date] = []
    new_cursor = cursor
    if rest and rotating > 0:
        start = cursor % len(rest)
        for i in range(min(rotating, len(rest))):
            picked.append(rest[(start + i) % len(rest)])
        new_cursor = (start + rotating) % len(rest)
    return sorted(set(always + picked)), new_cursor


def parse_iso(d: Optional[str]) -> Optional[date]:
    if not d:
        return None
    return date.fromisoformat(d[:10])


def stays_config(search_cfg: dict) -> list[dict]:
    """The stay lengths to search, with the older single-length settings as a fallback."""
    stays = search_cfg.get("stays")
    if stays:
        return [dict(s) for s in stays]
    return [{"nights": int(search_cfg.get("nights", 1)),
             "always_check_next_days": int(search_cfg.get("always_check_next_days", 4)),
             "rotating_dates_per_run": int(search_cfg.get("rotating_dates_per_run", 6))}]


def plan_stays(today: date, search_cfg: dict, cursors: dict) -> tuple[list[tuple[date, int]], dict]:
    """(check-in, nights) pairs for this run, across every configured stay length, and the next cursors.

    Listings with a 2- or 3-night minimum stay are hidden from 1-night searches on Airbnb and
    Booking.com, so each length gets its own (smaller) set of check-in dates.
    """
    lookahead = int(search_cfg.get("lookahead_days", 60))
    out: list[tuple[date, int]] = []
    new_cursors: dict = {}
    for s in stays_config(search_cfg):
        n = int(s["nights"])
        key = str(n)
        dates, nxt = plan_dates(today, lookahead, int(s.get("always_check_next_days", 1)),
                                int(s.get("rotating_dates_per_run", 2)), int(cursors.get(key, 0)))
        new_cursors[key] = nxt
        out.extend((d, n) for d in dates)
    return out, new_cursors
