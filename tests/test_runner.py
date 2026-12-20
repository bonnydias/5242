"""End-to-end run with fake sources: matching, alerting, recording, dashboard."""
from datetime import date, timedelta

from towerwatch import runner
from towerwatch.db import DB
from towerwatch.models import NIGHTLY, YEARLY, Offer, SourceResult
from towerwatch.report import render


def fake_airbnb(ctx, state=None):
    offers = []
    first = ctx.stays[0][0]
    for d, n in ctx.stays:
        if n == 1:  # one-night stays: a deal on the first night only
            offers.append(Offer(source="airbnb", listing_id="111", title="Charming 1BR Sea View in 5242 Tower 1",
                                url="https://www.airbnb.com/rooms/111", kind=NIGHTLY,
                                price_total_aed=375 if d == first else 640, checkin=d.isoformat(),
                                checkout=(d + timedelta(days=1)).isoformat(), nights=1))
        offers.append(Offer(source="airbnb", listing_id="222", title="Marina Gate 2BR", url="u", kind=NIGHTLY,
                            price_total_aed=200 * n, checkin=d.isoformat(), nights=n))  # other building: ignored
    return SourceResult(source="airbnb", ok=True, offers=offers)


def fake_airbnb_min_stay(ctx, state=None):
    """A host with a 3-night minimum: only appears in 3-night searches."""
    offers = [Offer(source="airbnb", listing_id="333", title="Sea view 1BR | 52|42 Tower 2", url="u3", kind=NIGHTLY,
                    price_total_aed=1140, checkin=d.isoformat(), checkout=(d + timedelta(days=3)).isoformat(),
                    nights=3) for d, n in ctx.stays if n == 3]
    return SourceResult(source="airbnb", ok=True, offers=offers)


def fake_bayut(ctx, state=None):
    return SourceResult(source="bayut", ok=True, offers=[Offer(
        source="bayut", listing_id="9", title="1BR", url="u", kind=YEARLY, price_total_aed=128000,
        text="Dubai Marina / 5242 Towers / 5242 Tower 2")])


def broken(ctx, state=None):
    return SourceResult(source="booking", ok=False, blocked=True, error="captcha")


def test_full_run(cfg, monkeypatch):
    monkeypatch.setattr(runner, "REGISTRY", {"airbnb": fake_airbnb, "bayut": fake_bayut, "booking": broken})
    cfg["alerts"]["source_failure_alert_after"] = 2
    cfg["alerts"]["channels"]["console"] = True   # an alert counts as sent once a channel delivered it
    cfg["sources"]["bayut"].update(enabled=True, every_minutes=0)
    s1 = runner.run_check(cfg, today=date(2026, 12, 20))
    d = s1.to_dict()
    assert d["deal_count"] == 1 and d["cheapest_night"]["price"] == 375
    assert d["sources"]["airbnb"]["in_5242"] == sum(1 for x in s1.dates if x.endswith("x1"))
    assert d["sources"]["bayut"]["in_5242"] == 1
    assert {x.split("x")[1] for x in s1.dates} == {"1", "2", "3"}   # 1-, 2- and 3-night stays searched
    assert not d["sources"]["booking"]["ok"]

    s2 = runner.run_check(cfg, today=date(2026, 12, 20))
    kinds = [a["kind"] for a in s2.to_dict()["alerts_sent"]]
    assert "deal" not in kinds            # same deal is not repeated within 24 h
    assert "source_down" in kinds         # booking failed twice in a row
    s3 = runner.run_check(cfg, today=date(2026, 12, 20))
    assert "source_down" not in [a["kind"] for a in s3.to_dict()["alerts_sent"]]  # told you once

    db = DB(cfg["storage"]["db_path"])
    assert db.query("SELECT COUNT(*) AS n FROM listings")[0]["n"] == 2
    out = render(db, cfg, cfg["storage"]["report_path"])
    html = out.read_text()
    assert "5242 Price Watch" in html and "AED 375" in html and "blocked" in html


def test_crashing_source_is_contained(cfg, monkeypatch):
    def boom(ctx, state=None):
        raise ValueError("layout changed")
    monkeypatch.setattr(runner, "REGISTRY", {"agoda": boom})
    s = runner.run_check(cfg, today=date(2026, 12, 20))
    assert "crash: layout changed" in s.to_dict()["sources"]["agoda"]["error"]


def test_slow_sources_are_throttled(cfg, monkeypatch):
    calls = []

    def counted(ctx, state=None):
        calls.append(1)
        return fake_bayut(ctx, state)
    monkeypatch.setattr(runner, "REGISTRY", {"bayut": counted})
    cfg["sources"]["bayut"].update(enabled=True, every_minutes=180)
    runner.run_check(cfg, today=date(2026, 12, 20))
    s2 = runner.run_check(cfg, today=date(2026, 12, 20))
    assert len(calls) == 1 and s2.to_dict()["sources"]["bayut"]["skipped"]


def test_min_stay_listing_alerts_per_night(cfg, monkeypatch):
    monkeypatch.setattr(runner, "REGISTRY", {"airbnb": fake_airbnb_min_stay})
    cfg["alerts"]["channels"]["console"] = True
    s = runner.run_check(cfg, today=date(2026, 12, 20)).to_dict()
    deals = [a for a in s["alerts_sent"] if a["kind"] == "deal"]
    assert deals and deals[0]["price"] == 380                        # AED 1,140 / 3 nights
    assert "3-night stay" in deals[0]["title"] and "AED 1,140 total" in deals[0]["body"]
    assert s["cheapest_night"]["nights"] == 3


def test_old_history_is_pruned(cfg, monkeypatch):
    monkeypatch.setattr(runner, "REGISTRY", {"bayut": fake_bayut})
    cfg["sources"]["bayut"].update(enabled=True, every_minutes=0)
    runner.run_check(cfg, today=date(2026, 12, 20))
    db = DB(cfg["storage"]["db_path"])
    db.conn.execute("UPDATE observations SET observed_at='2025-01-01T00:00:00+00:00'")
    db.conn.commit()
    runner.run_check(cfg, today=date(2026, 12, 20))
    assert db.query("SELECT COUNT(*) AS n FROM observations")[0]["n"] == 1   # only today's row is left
