"""One check: plan dates, query every enabled source, keep only 5242 listings, alert, record."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

from .alerts import Alert, Notifier, build_alerts, dedupe, source_down_alert
from .building import BuildingMatcher
from .dates import plan_stays
from .db import DB
from .models import SourceResult
from .sources import DATED_SOURCES, REGISTRY
from .sources.base import Context

DUBAI = ZoneInfo("Asia/Dubai")


@dataclass
class RunSummary:
    run_id: int
    dates: list[str]
    sources: dict = field(default_factory=dict)
    matched: int = 0
    alerts_sent: list[dict] = field(default_factory=list)
    channel_errors: list[str] = field(default_factory=list)
    cheapest_night: Optional[dict] = None
    cheapest_month: Optional[dict] = None
    seconds: float = 0.0

    @property
    def deal_count(self) -> int:
        return sum(1 for a in self.alerts_sent if a["kind"] == "deal")

    def to_dict(self) -> dict:
        return {"run_id": self.run_id, "dates": self.dates, "sources": self.sources, "matched": self.matched,
                "alerts_sent": self.alerts_sent, "channel_errors": self.channel_errors,
                "cheapest_night": self.cheapest_night, "cheapest_month": self.cheapest_month,
                "seconds": round(self.seconds, 1),
                "deal_count": self.deal_count}


def run_check(cfg: dict, only: Optional[list[str]] = None, dry_run: bool = False, verbose: bool = False,
              today: Optional[date] = None) -> RunSummary:
    t0 = time.time()
    db = DB(cfg["storage"]["db_path"])
    matcher = BuildingMatcher(cfg["building"])
    today = today or datetime.now(DUBAI).date()
    cursors = db.get_state("stay_cursors", {}) or {}
    stays, next_cursors = plan_stays(today, cfg["search"], cursors)
    run_id = db.start_run()
    summary = RunSummary(run_id=run_id, dates=[f"{d.isoformat()}x{n}" for d, n in stays])
    ctx = Context(cfg=cfg, matcher=matcher, stays=stays, debug_dir=Path(cfg["storage"]["debug_dir"]), verbose=verbose)
    db_state = db.get_state("source_cache", {}) or {}

    all_matched = []
    results: list[SourceResult] = []
    for name, fetch in REGISTRY.items():
        if only and name not in only:
            continue
        scfg = cfg["sources"].get(name, {})
        if not scfg.get("enabled", True):
            continue
        every = float(scfg.get("every_minutes") or 0)
        last = db.get_state(f"last_fetch_{name}")
        if every and last and not only and (time.time() - last) < every * 60 - 30:
            summary.sources[name] = {"ok": True, "skipped": True, "blocked": False, "error": "", "raw": 0,
                                     "in_5242": 0, "requests": 0, "debug_files": [],
                                     "notes": [f"skipped: checked every {every:g} min"]}
            continue
        if verbose:
            print(f"→ {name}", flush=True)
        try:
            res = fetch(ctx, db_state)
        except Exception as exc:  # noqa: BLE001 - a crashing adapter is reported, never fatal
            res = SourceResult(source=name, ok=False, error=f"crash: {exc}")
        matched = matcher.filter(res.offers)
        if res.ok:
            db.set_state(f"last_fetch_{name}", time.time())
        results.append(res)
        all_matched.extend(matched)
        summary.sources[name] = {
            "ok": res.ok, "blocked": res.blocked, "error": res.error[:300], "raw": len(res.offers),
            "in_5242": len(matched), "requests": res.requests_made, "notes": res.notes,
            "debug_files": res.debug_files[-3:],
        }
    db.set_state("source_cache", db_state)
    db.set_state("stay_cursors", next_cursors)

    alerts: list[Alert] = build_alerts(db, all_matched, cfg)
    for res in results:
        status = db.update_source_status(res)
        limit = int(cfg["alerts"].get("source_failure_alert_after", 3))
        if not res.ok and status["consecutive_failures"] >= limit and not status["failure_alert_sent"]:
            alerts.append(source_down_alert(res.source, status["consecutive_failures"], res.error, res.blocked))
            if not dry_run:
                db.mark_failure_alert_sent(res.source)

    alerts = dedupe(db, alerts, float(cfg["alerts"].get("realert_hours", 24)))
    notifier = Notifier(cfg["alerts"]["channels"])
    for a in alerts:
        delivered = [] if dry_run else notifier.send(a)
        if dry_run:
            print(f"[dry-run] would alert: {a.title} | {a.body.splitlines()[0]} | {a.url}")
        if a.kind != "source_down" and notifier.reached_you(delivered):
            db.save_alert(a.key, a.price, a.title)
        summary.alerts_sent.append({"kind": a.kind, "title": a.title, "body": a.body, "url": a.url,
                                    "price": a.price, "channels": delivered})
    summary.channel_errors = notifier.errors

    db.record(run_id, all_matched)
    db.prune(int(cfg["storage"].get("keep_days", 180)))
    for res in results:
        if res.ok and res.offers and res.source not in DATED_SOURCES:
            db.set_state("seeded_" + res.source, True)

    nightly = [o for o in all_matched if o.kind == "nightly" and o.per_night_aed]
    if nightly:
        best = min(nightly, key=lambda o: o.per_night_aed)
        summary.cheapest_night = {"price": best.per_night_aed, "source": best.source, "checkin": best.checkin,
                                  "nights": best.nights or 1, "total": best.price_total_aed,
                                  "title": best.title, "url": best.url, "match": best.match}
    monthly = [o for o in all_matched if o.kind == "monthly"]
    if monthly:
        best_m = min(monthly, key=lambda o: o.price_total_aed)
        summary.cheapest_month = {"price": best_m.price_total_aed, "source": best_m.source,
                                  "checkin": best_m.checkin, "title": best_m.title, "url": best_m.url}
    summary.matched = len(all_matched)
    summary.seconds = time.time() - t0
    db.finish_run(run_id, summary.to_dict())
    return summary
