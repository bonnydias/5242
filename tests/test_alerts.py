from towerwatch.alerts import build_alerts, dedupe, effective_night_price
from towerwatch.db import DB
from towerwatch.models import CONFIRMED, LIKELY, MONTHLY, NIGHTLY, YEARLY, Offer


def night(price, lid="1", checkin="2026-12-21", base=None, beds=1.0, match=CONFIRMED, source="airbnb"):
    return Offer(source=source, listing_id=lid, title="5242 Tower 1 1BR", url="https://x/1", kind=NIGHTLY,
                 price_total_aed=price, checkin=checkin, checkout="2026-12-22", nights=1, base_per_night_aed=base,
                 bedrooms=beds, tower="1", match=match)


def test_deal_below_threshold(cfg):
    db = DB(cfg["storage"]["db_path"])
    alerts = build_alerts(db, [night(499), night(500, lid="2"), night(650, lid="3")], cfg)
    assert [a.kind for a in alerts] == ["deal"]
    assert "AED 499" in alerts[0].title and "Tower 1" in alerts[0].body


def test_compare_total_vs_base(cfg):
    o = night(470, base=360)
    assert effective_night_price(o, cfg["alerts"]) == 470          # all-in by default: not a deal
    cfg["alerts"]["compare"] = "base"
    assert effective_night_price(o, cfg["alerts"]) == 360
    cfg["alerts"]["compare"] = "total"
    cfg["alerts"]["add_tourism_dirham"] = True
    assert effective_night_price(night(385, beds=2.0), cfg["alerts"]) == 405   # 385 + 2 x 10


def test_unverified_label_and_opt_out(cfg):
    db = DB(cfg["storage"]["db_path"])
    a = build_alerts(db, [night(350, match=LIKELY)], cfg)
    assert "unverified" in a[0].body
    cfg["alerts"]["alert_on_likely"] = False
    assert build_alerts(db, [night(350, match=LIKELY)], cfg) == []


def test_dedupe_repeats_only_when_cheaper(cfg):
    db = DB(cfg["storage"]["db_path"])
    first = dedupe(db, build_alerts(db, [night(380)], cfg), 24)
    assert len(first) == 1
    db.save_alert(first[0].key, first[0].price, first[0].title)
    assert dedupe(db, build_alerts(db, [night(380)], cfg), 24) == []
    assert dedupe(db, build_alerts(db, [night(390)], cfg), 24) == []
    assert len(dedupe(db, build_alerts(db, [night(350)], cfg), 24)) == 1


def test_same_night_two_sources_both_reported_cheapest_first(cfg):
    db = DB(cfg["storage"]["db_path"])
    out = dedupe(db, build_alerts(db, [night(390, source="booking"), night(360, source="airbnb")], cfg), 24)
    assert [a.price for a in out] == [360, 390]


def test_price_drop_alert(cfg):
    db = DB(cfg["storage"]["db_path"])
    run = db.start_run()
    db.record(run, [night(700)])
    alerts = build_alerts(db, [night(600)], cfg)   # -14% >= 10%
    assert [a.kind for a in alerts] == ["drop"]
    assert build_alerts(db, [night(660)], cfg) == []   # -6%


def test_long_term_new_listing_only_after_first_run(cfg):
    db = DB(cfg["storage"]["db_path"])
    lt = Offer(source="bayut", listing_id="9", title="5242 Tower 2 1BR", url="u", kind=YEARLY,
               price_total_aed=130_000, match=CONFIRMED)
    assert build_alerts(db, [lt], cfg) == []        # first run: everything is "new", stay quiet
    db.set_state("seeded_bayut", True)
    assert [a.kind for a in build_alerts(db, [lt], cfg)] == ["new_listing"]
    cfg["alerts"]["yearly_threshold_aed"] = 140_000
    assert [a.kind for a in build_alerts(db, [lt], cfg)] == ["deal"]


def test_monthly_drop(cfg):
    db = DB(cfg["storage"]["db_path"])
    m = Offer(source="propertyfinder", listing_id="5", title="5242", url="u", kind=MONTHLY,
              price_total_aed=15_000, match=CONFIRMED)
    db.record(db.start_run(), [m])
    m2 = Offer(**{**m.__dict__, "price_total_aed": 12_500})
    assert [a.kind for a in build_alerts(db, [m2], cfg)] == ["drop"]


def test_monthly_stay_under_12k(cfg):
    db = DB(cfg["storage"]["db_path"])
    assert cfg["alerts"]["monthly_threshold_aed"] == 12000
    pf = Offer(source="propertyfinder", listing_id="m1", title="Furnished 1BR monthly", url="u", kind=MONTHLY,
               price_total_aed=9500, bedrooms=1.0, tower="1", match=CONFIRMED)
    ab = Offer(source="airbnb", listing_id="a1", title="52|42 1BR", url="u", kind=MONTHLY, price_total_aed=9800,
               checkin="2027-01-10", checkout="2027-02-09", nights=30, match=CONFIRMED)
    too_much = Offer(source="propertyfinder", listing_id="m2", title="2BR", url="u", kind=MONTHLY,
                     price_total_aed=12500, match=CONFIRMED)
    alerts = build_alerts(db, [pf, ab, too_much], cfg)
    assert [a.kind for a in alerts] == ["deal", "deal"]
    assert "1-month stay under target: AED 9,500" in alerts[0].title
    assert "30 nights from Sun 10 Jan" in alerts[1].body


def test_multi_night_keys_do_not_collide(cfg):
    db = DB(cfg["storage"]["db_path"])
    one = night(390)
    three = Offer(**{**one.__dict__, "price_total_aed": 1100, "nights": 3, "checkout": "2026-12-24"})
    keys = {a.key for a in build_alerts(db, [one, three], cfg)}
    assert len(keys) == 2


def test_alert_counts_as_sent_only_once_it_reaches_the_phone():
    from towerwatch.alerts import Notifier
    n = Notifier({"console": True, "ntfy": {"enabled": True}})
    assert not n.reached_you(["console"])          # ntfy failed: retry next run
    assert n.reached_you(["console", "ntfy"])
    assert Notifier({"console": True}).reached_you(["console"])   # no phone channel set up
