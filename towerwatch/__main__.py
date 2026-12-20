"""Command line: python -m towerwatch <command>.

Exit codes for `check` (useful for schedulers and Claude Code routines):
  0  ran, no new deal       2  ran, at least one new deal alert       3  every site failed
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import webbrowser
from pathlib import Path

from .alerts import Alert, Notifier, SOURCE_NAMES
from .config import load_config, save_user_config
from .db import DB


def cmd_check(cfg, args) -> int:
    from .runner import run_check
    from .report import render

    only = [s.strip() for s in args.only.split(",")] if args.only else None
    summary = run_check(cfg, only=only, dry_run=args.dry_run, verbose=args.verbose)
    db = DB(cfg["storage"]["db_path"])
    render(db, cfg, cfg["storage"]["report_path"])
    if cfg["storage"].get("history_dir"):
        from .persist import export_history
        export_history(db, cfg["storage"]["history_dir"])
    d = summary.to_dict()
    _log_line(cfg, d)
    if args.json:
        print(json.dumps(d, indent=2, default=str))
    else:
        if d["dates"]:
            lengths = sorted({int(x.split("x")[1]) for x in d["dates"]})
            print(f"\nChecked {len(d['dates'])} stays ({', '.join(f'{n}-night' for n in lengths)}; check-ins "
                  f"{min(x.split('x')[0] for x in d['dates'])} … {max(x.split('x')[0] for x in d['dates'])}) in {d['seconds']}s")
        else:
            print(f"\nNo short stays configured (search: stays:); checked listings only, in {d['seconds']}s")
        for name, s in d["sources"].items():
            state = "skipped" if s.get("skipped") else ("ok" if s["ok"] else ("BLOCKED" if s["blocked"] else "ERROR"))
            line = f"  {SOURCE_NAMES.get(name, name):16} {state:8} {s['in_5242']:3} in 5242 / {s['raw']:4} seen"
            if s["error"]:
                line += f"  ({s['error'][:90]})"
            print(line)
            for n in s["notes"]:
                print(f"  {'':16} note: {n}")
        if d["cheapest_night"]:
            c = d["cheapest_night"]
            stay = f" ({c['nights']}-night stay, AED {c['total']:,.0f} total)" if c.get("nights", 1) > 1 else ""
            print(f"\nCheapest night: AED {c['price']:,.0f}{stay} from {c['checkin'] or 'listed daily rate'} via "
                  f"{SOURCE_NAMES.get(c['source'], c['source'])} – {c['title']}\n  {c['url']}")
        if d.get("cheapest_month"):
            c = d["cheapest_month"]
            print(f"Cheapest month:  AED {c['price']:,.0f}{(' from ' + c['checkin']) if c['checkin'] else ''} via "
                  f"{SOURCE_NAMES.get(c['source'], c['source'])} – {c['title']}\n  {c['url']}")
        print(f"Alerts sent: {len(d['alerts_sent'])} ({d['deal_count']} deals)")
        for e in d["channel_errors"]:
            print(f"  alert channel problem: {e}")
        print(f"Dashboard: {cfg['storage']['report_path']}")
    ran = [s for s in d["sources"].values() if not s.get("skipped")]
    if ran and not any(s["ok"] for s in ran):
        return 3
    return 2 if d["deal_count"] else 0


def _log_line(cfg, d: dict) -> None:
    """One line per check in data/checks.log, so you can see the schedule is running."""
    from datetime import datetime
    parts = []
    for name, s in d["sources"].items():
        state = "skip" if s.get("skipped") else ("ok" if s["ok"] else ("blocked" if s["blocked"] else "error"))
        parts.append(f"{name}={state}:{s['in_5242']}")
    best = d.get("cheapest_night")
    line = (f"{datetime.now():%Y-%m-%d %H:%M} deals={d['deal_count']} "
            + (f"cheapest=AED{best['price']:.0f}@{best['checkin'] or 'daily'} " if best else "")
            + " ".join(parts))
    try:
        log = Path(cfg["storage"]["db_path"]).parent / "checks.log"
        with open(log, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def cmd_report(cfg, args) -> int:
    from .report import render
    out = render(DB(cfg["storage"]["db_path"]), cfg, cfg["storage"]["report_path"])
    print(out)
    if args.open:
        webbrowser.open(out.as_uri())
    return 0


def cmd_deals(cfg, args) -> int:
    from .report import collect
    data = collect(DB(cfg["storage"]["db_path"]), cfg)
    limit = args.under or data["threshold"]
    rows = [r for r in data["nightly"] if r["per_night_aed"] and r["per_night_aed"] < limit]
    if not rows:
        print(f"No night under AED {limit:,.0f} in the last 72 h of checks. Cheapest: "
              + (f"AED {data['nightly'][0]['per_night_aed']:,.0f}" if data["nightly"] else "nothing recorded yet"))
    for r in rows:
        n = r["nights"] or 1
        stay = "1 night" if n == 1 else f"{n} nights, AED {r['price_total_aed']:,.0f} total"
        print(f"AED {r['per_night_aed']:>6,.0f}/night  {r['checkin'] or 'daily rate':10}  {stay:24} "
              f"{SOURCE_NAMES.get(r['source'], r['source']):12} {r['title'][:50]}\n            {r['url']}")
    mlimit = args.month_under or data["monthly_target"]
    months = [r for r in data["months"] if not mlimit or r["price_total_aed"] < mlimit]
    print(f"\n1-month stays{f' under AED {mlimit:,.0f}' if mlimit else ''}: {len(months)}"
          + ("" if months or not data["months"] else f" (cheapest AED {data['months'][0]['price_total_aed']:,.0f})"))
    for r in months[:15]:
        start = f"from {r['checkin']}" if r["checkin"] else "monthly listing"
        print(f"AED {r['price_total_aed']:>7,.0f}/month  {start:22} {SOURCE_NAMES.get(r['source'], r['source']):16} "
              f"{r['title'][:50]}\n            {r['url']}")
    return 0


def cmd_status(cfg, args) -> int:
    db = DB(cfg["storage"]["db_path"])
    rows = db.source_statuses()
    if not rows:
        print("No checks run yet.")
    for s in rows:
        state = "ok" if s["consecutive_failures"] == 0 else f"failing x{s['consecutive_failures']}"
        print(f"{SOURCE_NAMES.get(s['source'], s['source']):16} {state:14} last ok: {s['last_ok_at'] or 'never'}  "
              f"listings: {s['last_count']}  {s['last_error'] or ''}"[:200])
    last = db.query("SELECT * FROM runs WHERE finished_at IS NOT NULL ORDER BY id DESC LIMIT 1")
    if last:
        print(f"Last run: {last[0]['finished_at']}")
    return 0


def cmd_test_alert(cfg, args) -> int:
    n = Notifier(cfg["alerts"]["channels"])
    sent = n.send(Alert(key="test", kind="deal", priority="high", url="https://www.airbnb.com/",
                        title="5242 watcher test alert",
                        body="If you can read this on your phone, deal alerts will reach you here."))
    print(f"Delivered via: {', '.join(sent) or 'nothing'}")
    for e in n.errors:
        print(f"Problem: {e}")
    remote = n.remote_enabled()
    if not remote:
        print("No phone or email channel is enabled yet (ntfy, telegram or email in config.yaml).")
        return 1
    return 0 if all(r in sent for r in remote) else 1


def _list_edit(cfg, section: str, source: str, listing_id: str) -> int:
    current = dict(cfg["building"].get(section) or {})
    ids = list(map(str, current.get(source, []) or []))
    if listing_id not in ids:
        ids.append(listing_id)
    current[source] = ids
    path = save_user_config({"building": {section: current}}, cfg.get("_path"))
    print(f"{'Pinned' if section == 'pinned' else 'Ignored'} {source} {listing_id} in {path}")
    return 0


def cmd_calibrate(cfg, args) -> int:
    db = DB(cfg["storage"]["db_path"])
    rows = db.query("SELECT DISTINCT source, listing_id, lat, lng FROM observations "
                    "WHERE match='confirmed' AND lat IS NOT NULL AND lng IS NOT NULL AND source='airbnb'")
    if len(rows) < 3:
        print(f"Only {len(rows)} confirmed Airbnb listings with map pins so far; run a few checks first.")
        return 1
    lat = statistics.median(r["lat"] for r in rows)
    lng = statistics.median(r["lng"] for r in rows)
    print(f"Median pin of {len(rows)} listings that name 5242: {lat:.5f}, {lng:.5f}")
    print(f"Current centre: {cfg['building']['center']['lat']}, {cfg['building']['center']['lng']}")
    if args.apply:
        save_user_config({"building": {"center": {"lat": round(lat, 5), "lng": round(lng, 5)}}}, cfg.get("_path"))
        print("Saved to config.yaml")
    return 0


def cmd_history(cfg, args) -> int:
    db = DB(cfg["storage"]["db_path"])
    rows = db.query("SELECT observed_at, checkin, per_night_aed, price_total_aed, kind, title FROM observations "
                    "WHERE source=? AND listing_id=? ORDER BY id", (args.source, args.listing_id))
    for r in rows:
        price = r["per_night_aed"] if r["kind"] == "nightly" else r["price_total_aed"]
        print(f"{r['observed_at']}  {r['checkin'] or r['kind']:10}  AED {price:,.0f}")
    print(f"{len(rows)} observations" + (f" – {rows[-1]['title']}" if rows else ""))
    return 0


def cmd_rematch(cfg, args) -> int:
    """Re-check stored listings against the current building rules (after you pin/ignore or edit config)."""
    from .building import BuildingMatcher
    from .models import Offer
    db = DB(cfg["storage"]["db_path"])
    matcher = BuildingMatcher(cfg["building"])
    rows = db.query("""SELECT o.* FROM observations o JOIN (SELECT source, listing_id, kind, MAX(id) AS id
                       FROM observations GROUP BY source, listing_id, kind) l ON l.id = o.id""")
    dropped = 0
    for r in rows:
        o = Offer(source=r["source"], listing_id=r["listing_id"], title=r["title"] or "", url=r["url"] or "",
                  kind=r["kind"], price_total_aed=r["price_total_aed"] or 0, bedrooms=r["bedrooms"],
                  tower=r["tower"], lat=r["lat"], lng=r["lng"],
                  text="5242" if r["match"] == "confirmed" and r["source"] in ("bayut", "propertyfinder", "dubizzle") else "")
        if matcher.classify(o) is None:
            dropped += 1
            print(f"drop {r['source']} {r['listing_id']}: {(r['title'] or '')[:60]}")
            if not args.dry_run:
                for table in ("observations", "listings"):
                    db.conn.execute(f"DELETE FROM {table} WHERE source=? AND listing_id=? AND kind=?",
                                    (r["source"], r["listing_id"], r["kind"]))
        elif o.match != r["match"] and not args.dry_run:
            db.conn.execute("UPDATE observations SET match=?, match_reason=? WHERE source=? AND listing_id=?",
                            (o.match, o.match_reason, r["source"], r["listing_id"]))
    db.conn.commit()
    print(f"{len(rows) - dropped} listings kept, {dropped} {'would be ' if args.dry_run else ''}removed")
    return 0


def cmd_demo(cfg, args) -> int:
    from .demo import build_demo
    out = build_demo(cfg)
    print(f"Sample dashboard (made-up prices, clearly labelled): {out}")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="towerwatch", description="Price watcher for 5242 Tower 1 & 2, Dubai Marina")
    p.add_argument("--config", help="path to config.yaml")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="check prices now, alert on deals, update the dashboard")
    c.add_argument("--only", help="comma-separated sources, e.g. airbnb,bayut")
    c.add_argument("--dry-run", action="store_true", help="print alerts instead of sending them")
    c.add_argument("--json", action="store_true", help="machine-readable summary")
    c.add_argument("-v", "--verbose", action="store_true")
    r = sub.add_parser("report", help="rebuild the HTML dashboard")
    r.add_argument("--open", action="store_true")
    d = sub.add_parser("deals", help="list nights under your target from recent checks")
    d.add_argument("--under", type=float, help="per-night price limit (default: your target)")
    d.add_argument("--month-under", type=float, help="1-month price limit (default: your monthly target)")
    sub.add_parser("status", help="which sites are working")
    sub.add_parser("test-alert", help="send a test notification through every enabled channel")
    for name in ("pin", "ignore"):
        x = sub.add_parser(name, help=f"{name} a listing (confirm it is / is not in 5242)")
        x.add_argument("source", choices=sorted(SOURCE_NAMES))
        x.add_argument("listing_id")
    cal = sub.add_parser("calibrate", help="re-centre the map search on listings that name 5242")
    cal.add_argument("--apply", action="store_true")
    h = sub.add_parser("history", help="price history of one listing")
    h.add_argument("source")
    h.add_argument("listing_id")
    rm = sub.add_parser("rematch", help="re-check stored listings against the current building rules")
    rm.add_argument("--dry-run", action="store_true")
    sub.add_parser("demo", help="build a sample dashboard with made-up data")
    args = p.parse_args(argv)
    cfg = load_config(args.config)
    hist = cfg["storage"].get("history_dir")
    if hist and not Path(cfg["storage"]["db_path"]).exists() and Path(hist).is_dir():
        from .persist import import_history   # fresh cloud machine: rebuild the database from the CSVs
        n = import_history(DB(cfg["storage"]["db_path"]), hist)
        print(f"Loaded {n} history rows from {hist}", file=sys.stderr)

    if args.cmd == "pin":
        return _list_edit(cfg, "pinned", args.source, args.listing_id)
    if args.cmd == "ignore":
        return _list_edit(cfg, "ignored", args.source, args.listing_id)
    handlers = {"check": cmd_check, "report": cmd_report, "deals": cmd_deals, "status": cmd_status,
                "test-alert": cmd_test_alert, "calibrate": cmd_calibrate, "history": cmd_history, "demo": cmd_demo,
                "rematch": cmd_rematch}
    return handlers[args.cmd](cfg, args)


if __name__ == "__main__":
    sys.exit(main())
