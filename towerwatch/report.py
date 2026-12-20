"""Static HTML dashboard (light theme, no external assets) built from the SQLite history."""
from __future__ import annotations

import base64
import html
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

from .alerts import SOURCE_NAMES
from .db import DB

DUBAI = ZoneInfo("Asia/Dubai")
E = html.escape


def _aed(x: Optional[float]) -> str:
    return "–" if x is None else f"AED {x:,.0f}"


def _unit(row) -> str:
    parts = []
    if row["tower"]:
        parts.append(f"T{row['tower']}")
    if row["bedrooms"] is not None:
        parts.append("Studio" if row["bedrooms"] == 0 else f"{row['bedrooms']:g}BR")
    return " · ".join(parts) or "–"


def _ago(iso: Optional[str]) -> str:
    if not iso:
        return "never"
    dt = datetime.fromisoformat(iso)
    mins = int((datetime.now(timezone.utc) - dt).total_seconds() // 60)
    if mins < 60:
        return f"{mins} min ago"
    if mins < 48 * 60:
        return f"{mins // 60} h ago"
    return f"{mins // 1440} days ago"


def _local(iso: Optional[str]) -> str:
    if not iso:
        return "–"
    return datetime.fromisoformat(iso).astimezone(DUBAI).strftime("%a %d %b, %H:%M")


def collect(db: DB, cfg: dict, today: Optional[date] = None) -> dict:
    today = today or datetime.now(DUBAI).date()
    threshold = float(cfg["alerts"]["nightly_threshold_aed"])
    since = (datetime.now(timezone.utc) - timedelta(hours=72)).isoformat()
    lookahead = int(cfg["search"]["lookahead_days"])
    end = (today + timedelta(days=lookahead)).isoformat()

    # Latest observation for each (source, listing, check-in) in the last 72 h.
    nightly = db.query(
        """SELECT o.* FROM observations o JOIN (
               SELECT source, listing_id, checkin, IFNULL(nights, 1) AS n, MAX(id) AS id FROM observations
               WHERE kind='nightly' AND observed_at >= ? AND (checkin IS NULL OR (checkin >= ? AND checkin <= ?))
               GROUP BY source, listing_id, checkin, n) last ON last.id = o.id
           ORDER BY o.per_night_aed ASC""", (since, today.isoformat(), end))
    calendar: dict[str, dict] = {}
    for r in nightly:
        if not r["checkin"]:
            continue
        cur = calendar.get(r["checkin"])
        if cur is None or r["per_night_aed"] < cur["price"]:
            calendar[r["checkin"]] = {"price": r["per_night_aed"], "source": r["source"], "title": r["title"],
                                      "url": r["url"], "nights": r["nights"] or 1}
    checked_dates = {r["checkin"] for r in db.query(
        "SELECT DISTINCT checkin FROM observations WHERE kind='nightly' AND observed_at >= ?", (since,)) if r["checkin"]}

    long_term = db.query(
        """SELECT o.* FROM observations o JOIN (
               SELECT source, listing_id, kind, IFNULL(checkin, '') AS c, MAX(id) AS id FROM observations
               WHERE kind IN ('monthly','yearly') AND observed_at >= ? AND (checkin IS NULL OR checkin >= ?)
               GROUP BY source, listing_id, kind, c) last ON last.id = o.id
           ORDER BY o.kind, o.price_total_aed ASC""",
        ((datetime.now(timezone.utc) - timedelta(days=7)).isoformat(), today.isoformat()))

    trend = db.query(
        """SELECT substr(observed_at, 1, 10) AS day, MIN(per_night_aed) AS low, AVG(per_night_aed) AS avg,
                  COUNT(DISTINCT source || listing_id) AS n
           FROM observations WHERE kind='nightly' AND per_night_aed > 0 GROUP BY day ORDER BY day""")
    alerts = db.query("SELECT * FROM alerts_sent ORDER BY sent_at DESC LIMIT 12")
    statuses = db.source_statuses()
    last_run = db.query("SELECT * FROM runs WHERE finished_at IS NOT NULL ORDER BY id DESC LIMIT 1")
    tracked = db.query("SELECT kind, COUNT(*) AS n FROM listings GROUP BY kind")
    under = [r for r in nightly if r["per_night_aed"] and r["per_night_aed"] < threshold]
    monthly_target = cfg["alerts"].get("monthly_threshold_aed")
    months = sorted((r for r in long_term if r["kind"] == "monthly"), key=lambda r: r["price_total_aed"])
    return {"today": today, "threshold": threshold, "lookahead": lookahead, "nightly": nightly,
            "calendar": calendar, "checked_dates": checked_dates, "long_term": long_term, "trend": trend,
            "alerts": alerts, "statuses": statuses, "last_run": last_run[0] if last_run else None,
            "tracked": {r["kind"]: r["n"] for r in tracked}, "under": under,
            "monthly_target": float(monthly_target) if monthly_target else None, "months": months}


def _trend_svg(trend, threshold: float) -> str:
    pts = [(r["day"], r["low"], r["avg"]) for r in trend if r["low"]]
    if len(pts) < 2:
        return '<p class="muted">The trend line appears after the watcher has run on two different days.</p>'
    w, h, pad = 760, 220, 42
    ys = [p[1] for p in pts] + [p[2] for p in pts] + [threshold]
    lo, hi = min(ys) * 0.9, max(ys) * 1.08
    sx = lambda i: pad + i * (w - pad * 1.5) / (len(pts) - 1)  # noqa: E731
    sy = lambda v: h - pad + 8 - (v - lo) / (hi - lo) * (h - pad * 1.6)  # noqa: E731
    low_line = " ".join(f"{sx(i):.1f},{sy(p[1]):.1f}" for i, p in enumerate(pts))
    avg_line = " ".join(f"{sx(i):.1f},{sy(p[2]):.1f}" for i, p in enumerate(pts))
    ty = sy(threshold)
    labels = "".join(
        f'<text x="{sx(i):.1f}" y="{h - 8}" text-anchor="middle" class="ax">{p[0][5:]}</text>'
        for i, p in enumerate(pts) if i in (0, len(pts) - 1) or i % max(1, len(pts) // 6) == 0)
    return f"""<svg viewBox="0 0 {w} {h}" role="img" aria-label="Lowest and average nightly price per day">
  <line x1="{pad}" x2="{w - pad / 2}" y1="{ty:.1f}" y2="{ty:.1f}" class="thr"/>
  <text x="{w - pad / 2}" y="{ty - 6:.1f}" text-anchor="end" class="thr-l">your target {_aed(threshold)}</text>
  <polyline points="{avg_line}" class="avg"/>
  <polyline points="{low_line}" class="low"/>
  {''.join(f'<circle cx="{sx(i):.1f}" cy="{sy(p[1]):.1f}" r="3" class="dot"><title>{p[0]}: lowest {_aed(p[1])}, average {_aed(p[2])}</title></circle>' for i, p in enumerate(pts))}
  <text x="{pad}" y="16" class="ax">{_aed(hi)}</text><text x="{pad}" y="{h - pad + 4}" class="ax">{_aed(lo)}</text>
  {labels}
</svg>
<div class="legend"><span class="sw low"></span>lowest night seen that day <span class="sw avg"></span>average across 5242 listings</div>"""


def _calendar_html(data: dict) -> str:
    cells = []
    thr = data["threshold"]
    for i in range(data["lookahead"]):
        d = data["today"] + timedelta(days=i)
        key = d.isoformat()
        info = data["calendar"].get(key)
        if info:
            p = info["price"]
            cls = "deal" if p < thr else ("near" if p < thr * 1.4 else "norm")
            n = info.get("nights", 1)
            stay = f" per night on a {n}-night stay" if n > 1 else ""
            tip = f"{d:%a %d %b}: {_aed(p)}{stay} on {SOURCE_NAMES.get(info['source'], info['source'])} – {info['title']}"
            inner = (f'<a href="{E(info["url"] or "#")}" target="_blank" rel="noopener">{p:,.0f}</a>'
                     + (f'<span class="ns">{n} nights</span>' if n > 1 else ""))
        else:
            cls = "none" if key in data["checked_dates"] else "todo"
            tip = f"{d:%a %d %b}: " + ("checked, nothing listed" if cls == "none" else "not checked yet")
            inner = "·"
        head = f'<span class="dow">{d:%a}</span><span class="dn">{d:%d %b}</span>'
        cells.append(f'<div class="day {cls}" title="{E(tip)}">{head}<span class="p">{inner}</span></div>')
    return '<div class="cal">' + "".join(cells) + "</div>"


def render(db: DB, cfg: dict, out_path: str | Path, demo: bool = False) -> Path:
    data = collect(db, cfg)
    thr = data["threshold"]
    dated = [r for r in data["nightly"] if r["checkin"]]
    best = dated[0] if dated else None
    hero = ""
    hero_path = Path(cfg["storage"].get("hero_image", ""))
    if hero_path.is_file():
        b64 = base64.b64encode(hero_path.read_bytes()).decode()
        hero = f'<div class="hero" style="background-image:url(data:image/jpeg;base64,{b64})"></div>'

    status_rows = []
    for s in data["statuses"]:
        if s["consecutive_failures"] == 0:
            badge = '<span class="b ok">working</span>'
        elif s["blocked"]:
            badge = '<span class="b bad">blocked</span>'
        else:
            badge = '<span class="b warn">error</span>'
        status_rows.append(
            f"<tr><td>{E(SOURCE_NAMES.get(s['source'], s['source']))}</td><td>{badge}</td>"
            f"<td>{_ago(s['last_ok_at'])}</td><td class='num'>{s['last_count']}</td>"
            f"<td class='muted small'>{E((s['last_error'] or '')[:140])}</td></tr>")

    def offer_row(r) -> str:
        p = r["per_night_aed"]
        cls = ' class="hit"' if p is not None and p < thr else ""
        when = datetime.fromisoformat(r["checkin"]).strftime("%a %d %b") if r["checkin"] else "listed daily rate"
        n = r["nights"] or 1
        stay = "1 night" if n == 1 else f"{n} nights · {_aed(r['price_total_aed'])}"
        flag = "" if r["match"] == "confirmed" else ' <span class="b warn" title="Pin is next to 5242 but the listing does not name the building">unverified</span>'
        return (f"<tr{cls}><td>{when}</td><td class='num strong'>{_aed(p)}</td><td class='small'>{stay}</td><td>{_unit(r)}</td>"
                f"<td>{E(SOURCE_NAMES.get(r['source'], r['source']))}</td>"
                f"<td><a href='{E(r['url'] or '#')}' target='_blank' rel='noopener'>{E((r['title'] or '')[:70])}</a>{flag}</td></tr>")

    per_listing, seen = [], set()
    for r in data["nightly"]:  # already sorted cheapest first: keep each listing's cheapest night
        key = (r["source"], r["listing_id"])
        if key not in seen:
            seen.add(key)
            per_listing.append(r)
    cheapest_rows = "".join(offer_row(r) for r in per_listing[:20]) or \
        '<tr><td colspan="6" class="muted">No short-stay prices recorded yet. Run <code>python -m towerwatch check</code>.</td></tr>'

    mt = data["monthly_target"]

    def lt_row(r) -> str:
        per = "month" if r["kind"] == "monthly" else "year"
        what = r["kind"]
        if r["checkin"]:
            what = f"{r['nights']} nights from {datetime.fromisoformat(r['checkin']):%d %b}"
        hit = ' class="hit"' if mt and r["kind"] == "monthly" and r["price_total_aed"] < mt else ""
        return (f"<tr{hit}><td>{what}</td><td class='num strong'>{_aed(r['price_total_aed'])}<span class='muted'>/{per}</span></td>"
                f"<td>{_unit(r)}</td><td>{E(SOURCE_NAMES.get(r['source'], r['source']))}</td>"
                f"<td><a href='{E(r['url'] or '#')}' target='_blank' rel='noopener'>{E((r['title'] or '')[:70])}</a></td></tr>")
    lt_sorted = sorted(data["long_term"], key=lambda r: (r["kind"] != "monthly", r["price_total_aed"]))
    lt_rows = "".join(lt_row(r) for r in lt_sorted[:40]) or \
        '<tr><td colspan="5" class="muted">No monthly or yearly listings recorded yet.</td></tr>'
    alert_rows = "".join(f"<li><span class='muted'>{_local(a['sent_at'])}</span> {E(a['message'] or '')}</li>"
                         for a in data["alerts"]) or "<li class='muted'>No alerts sent yet.</li>"
    lr = data["last_run"]
    tracked = data["tracked"]
    demo_banner = ('<div class="demo">SAMPLE DATA – these prices are made up to show the layout. '
                   'Real prices appear after the first live check.</div>') if demo else ""

    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>5242 Price Watch</title>
<meta name="claude:search" content="A price-watch dashboard for short stays and rentals in two Dubai Marina towers. It shows the cheapest night per date on a 60-day calendar, the cheapest listings with links, monthly and yearly rents, a price trend and which booking sites are being checked. Light theme with a night skyline photo; similar to a hotel price tracker or rent monitor.">
<style>
:root{{--ink:#1d2433;--muted:#6b7385;--line:#e6e8ee;--bg:#f7f8fb;--card:#fff;--blue:#1f6feb;--green:#13804b;--greenbg:#e5f6ec;
--amber:#9a6200;--amberbg:#fff4dc;--red:#b42318;--redbg:#fdecea}}
*{{box-sizing:border-box}}body{{margin:0;font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;color:var(--ink);background:var(--bg)}}
.wrap{{max-width:1080px;margin:0 auto;padding:24px 20px 60px}}
.hero{{height:220px;border-radius:16px;background-size:cover;background-position:center 40%;margin-bottom:-60px}}
header{{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:20px 24px;position:relative;margin:0 16px 20px}}
h1{{margin:0;font-size:26px;letter-spacing:-.01em}}h2{{font-size:17px;margin:0 0 12px}}
.sub{{color:var(--muted);margin-top:4px}}
.kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:14px;margin-bottom:20px}}
.kpi{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px 18px}}
.kpi .l{{color:var(--muted);font-size:13px}}.kpi .v{{font-size:26px;font-weight:650;margin-top:2px}}.kpi .s{{font-size:13px;color:var(--muted)}}
.kpi.hit{{background:var(--greenbg);border-color:#b8e3c9}}.kpi.hit .v{{color:var(--green)}}
section{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px 20px;margin-bottom:18px}}
table{{width:100%;border-collapse:collapse;font-size:14px}}th,td{{text-align:left;padding:8px 8px;border-bottom:1px solid var(--line);vertical-align:top}}
th{{color:var(--muted);font-weight:550;font-size:12.5px;text-transform:uppercase;letter-spacing:.03em}}
tr.hit td{{background:var(--greenbg)}}.num{{text-align:right;white-space:nowrap}}.strong{{font-weight:650}}
a{{color:var(--blue);text-decoration:none}}a:hover{{text-decoration:underline}}
.muted{{color:var(--muted)}}.small{{font-size:12.5px}}
.b{{display:inline-block;padding:1px 8px;border-radius:99px;font-size:12px;font-weight:600}}
.b.ok{{background:var(--greenbg);color:var(--green)}}.b.warn{{background:var(--amberbg);color:var(--amber)}}.b.bad{{background:var(--redbg);color:var(--red)}}
.cal{{display:grid;grid-template-columns:repeat(auto-fill,minmax(66px,1fr));gap:6px}}
.day{{border:1px solid var(--line);border-radius:10px;padding:6px 6px 8px;text-align:center;font-size:12px}}
.day .dow{{display:block;color:var(--muted)}}.day .dn{{display:block;font-weight:600}}.day .p{{display:block;font-size:14px;font-weight:650;margin-top:2px}}.day .ns{{display:block;font-size:11px;font-weight:500;color:var(--muted)}}
.day.deal{{background:var(--greenbg);border-color:#9fd8b6}}.day.deal a{{color:var(--green)}}
.day.near{{background:var(--amberbg);border-color:#f1d79c}}.day.near a{{color:var(--amber)}}
.day.norm a{{color:var(--ink)}}.day.todo,.day.none{{color:#b5bac6}}
.legend{{font-size:12.5px;color:var(--muted);margin-top:6px}}.sw{{display:inline-block;width:18px;height:3px;vertical-align:middle;margin:0 6px 0 14px}}
.sw.low{{background:var(--blue)}}.sw.avg{{background:#9aa3b5}}
svg{{width:100%;height:auto}}svg .low{{fill:none;stroke:var(--blue);stroke-width:2.5}}svg .avg{{fill:none;stroke:#9aa3b5;stroke-width:2;stroke-dasharray:4 4}}
svg .dot{{fill:var(--blue)}}svg .thr{{stroke:var(--green);stroke-width:1.5;stroke-dasharray:6 4}}svg .thr-l{{fill:var(--green);font-size:12px}}svg .ax{{fill:var(--muted);font-size:11px}}
ul.alerts{{margin:0;padding-left:18px}}.demo{{background:var(--amberbg);color:var(--amber);border:1px solid #f1d79c;border-radius:10px;padding:10px 14px;margin-bottom:16px;font-weight:600}}
.cal-legend span{{display:inline-block;width:12px;height:12px;border-radius:3px;vertical-align:-1px;margin:0 5px 0 12px;border:1px solid var(--line)}}
code{{background:#eef0f5;padding:1px 5px;border-radius:5px;font-size:13px}}
@media (max-width:640px){{.hero{{height:150px}}td:nth-child(5){{display:none}}}}
</style></head><body><div class="wrap">
{demo_banner}{hero}
<header><h1>5242 Price Watch</h1>
<div class="sub">5242 Tower 1 &amp; Tower 2, Dubai Marina · alert when one night is under <b>{_aed(thr)}</b>
{('(all-in: fees included)' if cfg['alerts'].get('compare', 'total') == 'total' else '(headline rate)')}
· last check {_local(lr['finished_at']) if lr else 'not run yet'}</div></header>

<div class="kpis">
 <div class="kpi{' hit' if best and best['per_night_aed'] < thr else ''}"><div class="l">Cheapest night found (next {data['lookahead']} days)</div>
  <div class="v">{_aed(best['per_night_aed']) if best else '–'}</div>
  <div class="s">{(datetime.fromisoformat(best['checkin']).strftime('%a %d %b') + ' · ' + SOURCE_NAMES.get(best['source'], best['source']) + ((' · ' + str(best['nights']) + '-night stay') if (best['nights'] or 1) > 1 else '')) if best and best['checkin'] else ''}</div></div>
 <div class="kpi{' hit' if data['under'] else ''}"><div class="l">Nights under {_aed(thr)}</div><div class="v">{len(data['under'])}</div><div class="s">in the last 72 h of checks</div></div>
 <div class="kpi{' hit' if mt and data['months'] and data['months'][0]['price_total_aed'] < mt else ''}"><div class="l">Cheapest 1-month stay{(' (target ' + _aed(mt) + ')') if mt else ''}</div>
  <div class="v">{_aed(data['months'][0]['price_total_aed']) if data['months'] else '–'}</div>
  <div class="s">{(SOURCE_NAMES.get(data['months'][0]['source'], data['months'][0]['source']) + ' · ' + _unit(data['months'][0])) if data['months'] else 'none seen yet'}</div></div>
 <div class="kpi"><div class="l">5242 listings tracked</div><div class="v">{sum(tracked.values())}</div>
  <div class="s">{tracked.get('nightly', 0)} short-stay · {tracked.get('monthly', 0)} monthly · {tracked.get('yearly', 0)} yearly</div></div>
 <div class="kpi"><div class="l">Sites checked</div><div class="v">{sum(1 for s in data['statuses'] if s['consecutive_failures'] == 0)}/{len(data['statuses']) or 6}</div><div class="s">working right now</div></div>
</div>

<section><h2>Cheapest price per night, next {data['lookahead']} days</h2>
<div class="cal-legend small muted">Click a price to open the listing.<span style="background:var(--greenbg)"></span>under target<span style="background:var(--amberbg)"></span>within 40%<span></span>other</div><br>
{_calendar_html(data)}</section>

<section><h2>Cheapest upcoming night per listing</h2>
<p class="small muted">Includes 2- and 3-night stays, for hosts with a minimum stay. "Per night" is the stay total divided by its nights.</p>
<table><thead><tr><th>From</th><th class="num">Per night</th><th>Stay</th><th>Unit</th><th>Site</th><th>Listing</th></tr></thead>
<tbody>{cheapest_rows}</tbody></table></section>

<section><h2>Price trend</h2>{_trend_svg(data['trend'], thr)}</section>

<section><h2>1-month stays and yearly rentals in 5242</h2><table><thead><tr><th>Type</th><th class="num">Rent</th><th>Unit</th><th>Site</th><th>Listing</th></tr></thead>
<tbody>{lt_rows}</tbody></table></section>

<section><h2>Site health</h2><p class="small muted">If a site stays blocked or broken you will get an alert, because a silent failure means missed deals.</p>
<table><thead><tr><th>Site</th><th>Status</th><th>Last success</th><th class="num">Listings</th><th>Last error</th></tr></thead>
<tbody>{''.join(status_rows) or '<tr><td colspan=5 class=muted>Not run yet.</td></tr>'}</tbody></table></section>

<section><h2>Recent alerts</h2><ul class="alerts">{alert_rows}</ul></section>
<p class="small muted">Prices are what each site showed for {cfg['search']['guests']} guests. Dubai Tourism Dirham
(about AED 10–15 per bedroom per night) is often charged separately at check-in. Generated {datetime.now(DUBAI):%d %b %Y %H:%M} Dubai time.</p>
</div></body></html>"""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    return out
