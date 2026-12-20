"""Agoda: official Affiliate API when you have keys (reliable), otherwise the public search page."""
from __future__ import annotations

import json
import re
import urllib.request
from datetime import timedelta
from typing import Optional
from urllib.parse import quote

from ..config import env
from ..models import NIGHTLY, Offer, SourceResult
from .base import Context, looks_blocked, parse_money

NAME = "agoda"
API_URL = "http://affiliateapi7643.agoda.com/affiliateservice/lt_v1"
_SLUG = re.compile(r"agoda\.com/(?:[a-z]{2}-[a-z]{2}/)?([^/?#]+)/hotel/", re.I)

CARD_JS = r"""
() => Array.from(document.querySelectorAll('[data-selenium="hotel-item"], li[data-hotelid], [data-element-name="property-card"]')).map(c => {
  const q = s => c.querySelector(s);
  const txt = s => (q(s) && q(s).innerText || '').trim();
  const a = q('a[href*="/hotel/"]') || q('a[href*=".html"]') || q('a');
  return {
    id: c.getAttribute('data-hotelid') || c.getAttribute('data-property-id') || '',
    name: txt('[data-selenium="hotel-name"]') || txt('h3'),
    price: txt('[data-selenium="display-price"]') || txt('[data-element-name="final-price"]'),
    url: a ? a.href : '',
    text: (c.innerText || '').slice(0, 1200)
  };
})
"""


def api_request(site_id: str, api_key: str, hotel_ids: list, checkin: str, checkout: str, guests: int) -> dict:
    body = {"criteria": {
        "additional": {"currency": "AED", "discountOnly": False, "language": "en-us",
                       "occupancy": {"numberOfAdult": guests, "numberOfChildren": 0}},
        "checkInDate": checkin, "checkOutDate": checkout, "hotelId": [int(h) for h in hotel_ids]}}
    req = urllib.request.Request(API_URL, data=json.dumps(body).encode(), method="POST", headers={
        "Content-Type": "application/json", "Authorization": f"{site_id}:{api_key}",
        "Accept-Encoding": "identity"})
    with urllib.request.urlopen(req, timeout=40) as resp:
        return json.loads(resp.read().decode("utf-8"))


def normalize_api(item: dict, checkin: str, checkout: str, nights: int) -> Optional[Offer]:
    rate = item.get("dailyRate")
    if not rate:
        return None
    return Offer(
        source=NAME, listing_id=str(item.get("hotelId")), title=item.get("hotelName", ""),
        url=item.get("landingURL", ""), kind=NIGHTLY, price_total_aed=round(float(rate) * nights, 2),
        checkin=checkin, checkout=checkout, nights=nights, base_per_night_aed=float(rate),
        fees_included=None, lat=item.get("latitude"), lng=item.get("longitude"),
        text=item.get("roomtypeName", ""))


def normalize_card(card: dict, checkin: str, checkout: str, nights: int) -> Optional[Offer]:
    price = parse_money(card.get("price"))
    if not price or not card.get("name"):
        return None
    url = (card.get("url") or "").split("?")[0]
    m = _SLUG.search(url)
    lid = card.get("id") or (m.group(1) if m else "") or url or card["name"]
    # Agoda's search card shows the per-night price for the stay; taxes are usually added at checkout.
    return Offer(
        source=NAME, listing_id=str(lid), title=card["name"],
        url=f"{url}?checkIn={checkin}&los={nights}&adults=2&rooms=1&currency=AED" if url else "",
        kind=NIGHTLY, price_total_aed=round(price * nights, 2), checkin=checkin, checkout=checkout,
        nights=nights, base_per_night_aed=price, fees_included=False, text=card.get("text", ""))


def fetch(ctx: Context, db_state: Optional[dict] = None) -> SourceResult:
    res = SourceResult(source=NAME, ok=False)
    scfg = ctx.cfg["sources"]["agoda"]
    guests = int(ctx.search.get("guests", 2))
    site_id, api_key = env(scfg.get("site_id_env")), env(scfg.get("api_key_env"))
    errors: list[str] = []

    if site_id and api_key and scfg.get("hotel_ids"):
        for d, nights in ctx.stays:
            checkin, checkout = d.isoformat(), (d + timedelta(days=nights)).isoformat()
            try:
                data = api_request(site_id, api_key, scfg["hotel_ids"], checkin, checkout, guests)
                res.requests_made += 1
                for it in data.get("results", []) or []:
                    o = normalize_api(it, checkin, checkout, nights)
                    if o:
                        o.match_reason = "Agoda hotel id you listed"
                        res.offers.append(o)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"api {checkin}: {exc}")
        res.ok = not errors or bool(res.offers)
        res.error = "; ".join(errors)
        res.notes.append("used Agoda Affiliate API")
        return res

    from .browser import browser_page, dismiss_cookie_banners
    try:
        with browser_page(ctx) as page:
            for d, nights in ctx.stays:
                checkin = d.isoformat()
                checkout = (d + timedelta(days=nights)).isoformat()
                url = (f"https://www.agoda.com/search?city={scfg.get('city_id', 2994)}&checkIn={checkin}&los={nights}"
                       f"&rooms=1&adults={guests}&children=0&priceCur=AED&locale=en-gb&sort=priceLowToHigh"
                       f"&textToSearch={quote(scfg.get('text_query', '5242 Dubai Marina'))}")
                page.goto(url, wait_until="domcontentloaded", timeout=60_000)
                res.requests_made += 1
                dismiss_cookie_banners(page)
                try:
                    page.wait_for_selector('[data-selenium="hotel-item"], li[data-hotelid], [data-element-name="property-card"]',
                                           timeout=25_000)
                    page.mouse.wheel(0, 4000)
                    page.wait_for_timeout(2500)
                except Exception:  # noqa: BLE001
                    html = page.content()
                    blocked = looks_blocked(200, html)
                    res.blocked = res.blocked or blocked
                    res.debug_files.append(ctx.save_debug(NAME, f"{'blocked' if blocked else 'nocards'}-{checkin}", html))
                    errors.append(f"{checkin}: {'bot check' if blocked else 'no property cards found'}")
                    # Blocked, or the page layout changed: the other dates would fail the same way,
                    # so stop here instead of waiting on each one (run /fix-source agoda).
                    break
                cards = page.evaluate(CARD_JS)
                for c in cards:
                    o = normalize_card(c, checkin, checkout, nights)
                    if o:
                        res.offers.append(o)
                ctx.log(f"agoda {checkin}: {len(cards)} cards")
                ctx.pause()
    except Exception as exc:  # noqa: BLE001
        errors.append(str(exc)[:300])
    res.ok = not errors or bool(res.offers)
    res.error = "; ".join(errors)
    return res
