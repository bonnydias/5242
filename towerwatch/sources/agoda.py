"""Agoda: find the 5242 properties through Agoda's own search suggestions, then price each one.

Tested live on 20 Dec 2026:
- The search page ignores free text ("5242" returns all ~6,100 Dubai properties), but the suggestion
  feed behind the search box returns 5242 properties by name with their Agoda ids
  ("The 5242 Tower 1 Dubai Marina - AL Maraseem", "Sea View 2BD in new 52 42 tower Dubai Marina", ...).
- A search with `selectedproperty=<id>` shows that property's card first, priced
  "Per night before taxes USD 350" (Agoda chose USD even when AED was asked for; the dirham is
  pegged at 3.6725 per US dollar, so the conversion is exact).
- Prices are before taxes: 5% VAT is added as an estimate and alerts never call Agoda prices "all-in".
With Affiliate API keys (AGODA_SITE_ID / AGODA_API_KEY) and `hotel_ids`, the official API is used instead.
"""
from __future__ import annotations

import json
import re
import time
import urllib.request
from datetime import timedelta
from typing import Optional
from urllib.parse import quote

from ..config import env
from ..models import NIGHTLY, Offer, SourceResult
from .base import Context, http_get, looks_blocked

NAME = "agoda"
API_URL = "http://affiliateapi7643.agoda.com/affiliateservice/lt_v1"
SUGGEST = ("https://www.agoda.com/api/cronos/search/GetUnifiedSuggestResult/3/1/1/0/en-gb/"
           "?searchText={q}&origin=AE&cid=-1&pageTypeId=1&logtime=0&isHotelLandSearch=true")
USD_TO_AED = 3.6725   # fixed peg
_CUR_AMOUNT = re.compile(r"(USD|AED|US\$|\$|د\.إ)\s*([\d,]+(?:\.\d+)?)", re.I)

CARD_JS = r"""
(pid) => {
  const c = document.querySelector(`li[data-hotelid="${pid}"]`);
  if (!c) return null;
  const q = s => (c.querySelector(s) || {}).innerText || '';
  return { name: q('[data-selenium="hotel-name"]'), final: q('[data-element-name="final-price"]'),
           label: q('[data-element-name="property-card-price"]'), text: (c.innerText || '').slice(0, 1500) };
}
"""


def discover(ctx: Context, db_state: Optional[dict]) -> dict[str, str]:
    """{agoda property id: name} for properties whose name says 5242, refreshed once a day."""
    cache = (db_state or {}).get("agoda_props")
    if cache and time.time() - cache.get("at", 0) < 24 * 3600:
        return cache["props"]
    props: dict[str, str] = {}
    for q in ctx.cfg["sources"]["agoda"].get("name_queries", ["5242 Tower", "52 42 Tower", "52/42 Tower"]):
        status, body = http_get(SUGGEST.format(q=quote(q)), ctx, accept_json=True)
        if status != 200:
            continue
        try:
            items = json.loads(body).get("SuggestionList") or []
        except json.JSONDecodeError:
            continue
        for it in items:
            name, oid = str(it.get("Name") or ""), it.get("ObjectID")
            if oid and ctx.matcher.names_building(name):
                props[str(oid)] = name
        ctx.pause()
    for hid in ctx.cfg["sources"]["agoda"].get("hotel_ids") or []:
        props.setdefault(str(hid), "")
    if db_state is not None and props:
        db_state["agoda_props"] = {"at": time.time(), "props": props}
    return props


def card_price_aed(card: dict) -> Optional[float]:
    """Per-night price before taxes, in AED, from the selected property's card."""
    for field in (card.get("final") or "", card.get("label") or "", card.get("text") or ""):
        m = _CUR_AMOUNT.search(field.replace("\xa0", " "))
        if m:
            amount = float(m.group(2).replace(",", ""))
            return round(amount * (USD_TO_AED if m.group(1).upper() in ("USD", "US$", "$") else 1), 2)
    return None


def make_offer(pid: str, name: str, per_night_aed: float, checkin: str, checkout: str, nights: int,
               vat_pct: float) -> Offer:
    total = per_night_aed * nights * (1 + vat_pct / 100)
    return Offer(source=NAME, listing_id=pid, title=name,
                 url=f"https://www.agoda.com/search?hotel={pid}&selectedproperty={pid}&checkIn={checkin}&los={nights}&rooms=1&adults=2",
                 kind=NIGHTLY, price_total_aed=round(total, 2), checkin=checkin, checkout=checkout, nights=nights,
                 base_per_night_aed=per_night_aed, fees_included=False,
                 extra={"note": f"before taxes + est. {vat_pct:g}% VAT"})


def _api_request(site_id: str, api_key: str, hotel_ids: list, checkin: str, checkout: str, guests: int) -> dict:
    body = {"criteria": {
        "additional": {"currency": "AED", "discountOnly": False, "language": "en-us",
                       "occupancy": {"numberOfAdult": guests, "numberOfChildren": 0}},
        "checkInDate": checkin, "checkOutDate": checkout, "hotelId": [int(h) for h in hotel_ids]}}
    req = urllib.request.Request(API_URL, data=json.dumps(body).encode(), method="POST", headers={
        "Content-Type": "application/json", "Authorization": f"{site_id}:{api_key}", "Accept-Encoding": "identity"})
    with urllib.request.urlopen(req, timeout=40) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _pick_stays(ctx: Context, limit: int) -> list:
    """A few of the run's stays, spread across lengths AND across the date window.

    Each costs one page per property. The nearest dates are often fully booked (a live run on
    20 Dec priced none of the 10 properties for that night and the next), so dates are taken from
    the far end of each length's list first, then the near end, then the middle.
    """
    by_len: dict[int, list] = {}
    for d, n in sorted(ctx.stays):
        by_len.setdefault(n, []).append((d, n))
    def spread(items: list) -> list:
        out, lo, hi, take_hi = [], 0, len(items) - 1, True
        while lo <= hi:
            out.append(items[hi] if take_hi else items[lo])
            hi, lo = (hi - 1, lo) if take_hi else (hi, lo + 1)
            take_hi = not take_hi
        return out
    queues = {n: spread(v) for n, v in by_len.items()}
    picked = []
    while len(picked) < limit and any(queues.values()):
        for n in sorted(queues):
            if queues[n] and len(picked) < limit:
                picked.append(queues[n].pop(0))
    return picked


def fetch(ctx: Context, db_state: Optional[dict] = None) -> SourceResult:
    res = SourceResult(source=NAME, ok=False)
    scfg = ctx.cfg["sources"]["agoda"]
    guests = int(ctx.search.get("guests", 2))
    vat = float(scfg.get("vat_estimate_pct", 5))
    errors: list[str] = []
    site_id, api_key = env(scfg.get("site_id_env")), env(scfg.get("api_key_env"))
    stays = _pick_stays(ctx, int(scfg.get("max_stays", 4)))

    if site_id and api_key and scfg.get("hotel_ids"):   # official Affiliate API
        for d, nights in ctx.stays:
            checkin, checkout = d.isoformat(), (d + timedelta(days=nights)).isoformat()
            try:
                data = _api_request(site_id, api_key, scfg["hotel_ids"], checkin, checkout, guests)
                res.requests_made += 1
                for it in data.get("results", []) or []:
                    if it.get("dailyRate"):
                        res.offers.append(make_offer(str(it.get("hotelId")), it.get("hotelName", ""),
                                                     float(it["dailyRate"]), checkin, checkout, nights, vat))
            except Exception as exc:  # noqa: BLE001
                errors.append(f"api {checkin}: {exc}")
        res.ok = not errors or bool(res.offers)
        res.error = "; ".join(errors)
        return res

    try:
        props = discover(ctx, db_state)
    except Exception as exc:  # noqa: BLE001
        res.error = f"suggestion feed: {exc}"
        return res
    if not props:
        res.error = "Agoda's suggestion feed returned no property naming 5242"
        return res
    res.notes.append(f"{len(props)} Agoda properties name 5242; priced for {len(stays)} stays")

    from .browser import browser_page, dismiss_cookie_banners
    sold_out = 0
    try:
        with browser_page(ctx) as page:
            for d, nights in stays:
                checkin, checkout = d.isoformat(), (d + timedelta(days=nights)).isoformat()
                for pid, name in props.items():
                    url = (f"https://www.agoda.com/search?hotel={pid}&selectedproperty={pid}&city=2994&checkIn={checkin}"
                           f"&los={nights}&rooms=1&adults={guests}&children=0&priceCur=AED&locale=en-gb")
                    page.goto(url, wait_until="domcontentloaded", timeout=60_000)
                    res.requests_made += 1
                    dismiss_cookie_banners(page)
                    try:
                        page.wait_for_selector("li[data-hotelid]", timeout=25_000)
                        page.wait_for_timeout(1500)
                    except Exception:  # noqa: BLE001
                        html = page.content()
                        if looks_blocked(200, html):
                            res.blocked = True
                            res.debug_files.append(ctx.save_debug(NAME, f"blocked-{checkin}", html))
                            raise RuntimeError("Agoda showed a bot check")
                        res.debug_files.append(ctx.save_debug(NAME, f"nocards-{pid}-{checkin}", html))
                        errors.append(f"{checkin} x{nights} {pid}: no result cards")
                        continue
                    card = page.evaluate(CARD_JS, pid)
                    if card and re.search(r"sold out", card.get("text") or "", re.I):
                        sold_out += 1   # "Sold out on your dates!" (seen live 25 Dec for Jan dates)
                        ctx.pause()
                        continue
                    price = card_price_aed(card) if card else None
                    if price:   # not shown = not available for these dates
                        res.offers.append(make_offer(pid, card.get("name") or name, price, checkin, checkout, nights, vat))
                        ctx.log(f"agoda {checkin} x{nights} {pid}: AED {price:,.0f}/night before taxes - {name[:50]}")
                    ctx.pause()
    except Exception as exc:  # noqa: BLE001
        errors.append(str(exc)[:300])
    if sold_out:
        res.notes.append(f"{sold_out} of {len(props) * len(stays)} property-stays were sold out on Agoda")
    res.ok = (not errors) or bool(res.offers) or sold_out > 0
    res.error = "; ".join(errors[:5])
    return res
