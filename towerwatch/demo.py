"""Build a sample dashboard from made-up data so you can see the layout before the first real check."""
from __future__ import annotations

import copy
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .db import DB
from .models import MONTHLY, NIGHTLY, YEARLY, Offer, SourceResult
from .report import render

DUBAI = ZoneInfo("Asia/Dubai")


def build_demo(cfg: dict) -> Path:
    cfg = copy.deepcopy(cfg)
    root = Path(cfg["storage"]["db_path"]).parent
    db_path = root / "demo.db"
    db_path.unlink(missing_ok=True)
    db = DB(db_path)
    rng = random.Random(5242)
    today = datetime.now(DUBAI).date()
    units = [("1", 1.0, "Sample 1BR, Bluewaters view"), ("2", 1.0, "Sample 1BR, marina view"),
             ("1", 2.0, "Sample 2BR, sea view"), ("2", 0.0, "Sample studio"), ("1", 3.0, "Sample 3BR")]
    base_rates = {0.0: 430, 1.0: 560, 2.0: 900, 3.0: 1400}
    sources = ["airbnb", "booking", "agoda"]
    # 8 days of history so the trend line has shape
    for back in range(7, -1, -1):
        run = db.start_run()
        obs_time = datetime.now(timezone.utc) - timedelta(days=back)
        offers = []
        for i in range(45):
            d = today + timedelta(days=i)
            weekend = d.weekday() in (4, 5)
            for j, (tower, beds, title) in enumerate(units):
                src = sources[j % 3]
                rate = base_rates[beds] * (1.25 if weekend else 1.0) * rng.uniform(0.82, 1.12)
                if i < 3:
                    rate *= 0.78  # last-minute softness
                offers.append(Offer(source=src, listing_id=f"demo{j}", title=title, url="#", kind=NIGHTLY,
                                    price_total_aed=round(rate), checkin=d.isoformat(),
                                    checkout=(d + timedelta(days=1)).isoformat(), nights=1, tower=tower,
                                    bedrooms=beds, match="confirmed"))
        for k, (kind, price) in enumerate([(MONTHLY, 11_500), (MONTHLY, 14_000), (YEARLY, 125_000),
                                           (YEARLY, 165_000), (YEARLY, 240_000)]):
            offers.append(Offer(source=["bayut", "propertyfinder", "dubizzle"][k % 3], listing_id=f"lt{k}",
                                title=f"Sample {kind} listing", url="#", kind=kind,
                                price_total_aed=price * rng.uniform(0.97, 1.0), tower=str(k % 2 + 1),
                                bedrooms=float(k % 3 + 1), match="confirmed"))
        db.record(run, offers)
        db.conn.execute("UPDATE observations SET observed_at=? WHERE run_id=?", (obs_time.isoformat(), run))
        db.conn.execute("UPDATE runs SET finished_at=? WHERE id=?", (obs_time.isoformat(), run))
        db.conn.commit()
    for s in ["airbnb", "booking", "agoda", "bayut", "propertyfinder", "dubizzle"]:
        db.update_source_status(SourceResult(source=s, ok=True, offers=[None] * rng.randint(3, 20)))  # type: ignore[list-item]
    db.save_alert("demo", 352, "5242 deal: AED 352/night on Airbnb (sample)")
    return render(db, cfg, root / "demo-report.html", demo=True)
