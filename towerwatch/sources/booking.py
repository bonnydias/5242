"""Booking.com: properties nearest the two towers, for each planned stay, read from the result cards.

Tested live on 20 Dec 2026:
- A search centred on the towers' coordinates and sorted by distance lists 5242 apartments first
  ("Sleek 1BR at 5242 Tower 1 …", "Sea View 2BD in new 52 42 tower …"), 30–90 m from the centre.
- Booking ignores price filters in the URL, so none are used.
- On multi-night searches a card shows a "Per night" figure AND the stay total
  ("Per night / AED 951 / AED 3,800 / AED 3,208 / Original price AED 3,800. Current price AED 3,208.
  / 3 nights, 2 adults"). The stay total is what you pay; the per-night figure is not used.
"""
from __future__ import annotations

import re
from datetime import timedelta
from typing import Optional
from urllib.parse import parse_qs, urlparse

from ..models import NIGHTLY, Offer, SourceResult
from .base import Context, looks_blocked, parse_money

NAME = "booking"

CARD_JS = r"""
() => Array.from(document.querySelectorAll('[data-testid="property-card"]')).map(c => {
  const q = s => c.querySelector(s);
  const txt = s => (q(s) && q(s).innerText || '').trim();
  const link = q('a[data-testid="title-link"]') || q('a[data-testid="property-card-desktop-single-image"]') || q('a');
  return {
    name: txt('[data-testid="title"]'),
    url: link ? link.href : '',
    price: txt('[data-testid="price-and-discounted-price"]'),
    taxes: txt('[data-testid="taxes-and-charges"]'),
    address: txt('[data-testid="address"]'),
    distance: txt('[data-testid="distance"]'),
    unit: txt('[data-testid="recommended-units"]'),
    text: (c.innerText || '').slice(0, 2000)
  };
})
"""

_AED = re.compile(r"(?:AED|د\.إ)\s*([\d,]+(?:\.\d+)?)", re.I)
_CURRENT = re.compile(r"current price\s*(?:AED|د\.إ)\s*([\d,]+(?:\.\d+)?)", re.I)
_ORIGINAL = re.compile(r"original price\s*(?:AED|د\.إ)\s*([\d,]+(?:\.\d+)?)", re.I)
_TAXES = re.compile(r"\+\s*(?:AED|د\.إ)\s*([\d,]+(?:\.\d+)?)\s*taxes", re.I)
_DIST = re.compile(r"([\d.,]+)\s*(feet|ft|km|m|miles?|mi)\b", re.I)


def search_url(lat: float, lng: float, checkin: str, checkout: str, guests: int, offset: int = 0) -> str:
    return ("https://www.booking.com/searchresults.en-gb.html?"
            f"latitude={lat}&longitude={lng}&dest_type=latlong&checkin={checkin}&checkout={checkout}"
            f"&group_adults={guests}&no_rooms=1&group_children=0&selected_currency=AED"
            f"&order=distance_from_search&offset={offset}")


def listing_id_from_url(url: str) -> str:
    path = urlparse(url).path  # /hotel/ae/5242-tower-1-xyz.en-gb.html
    slug = path.rsplit("/", 1)[-1].split(".")[0]
    return slug or url


def distance_m(text: str) -> Optional[float]:
    """'150 feet from map centre' / '0.2 km from centre' / '600 m from …' -> metres."""
    m = _DIST.search(text or "")
    if not m:
        return None
    v = float(m.group(1).replace(",", ""))
    unit = m.group(2).lower()
    return round(v * {"feet": 0.3048, "ft": 0.3048, "km": 1000, "m": 1, "mile": 1609.34, "miles": 1609.34,
                      "mi": 1609.34}[unit], 1)


def stay_total(card: dict, nights: int) -> tuple[Optional[float], Optional[float]]:
    """(price for the whole stay, pre-discount price) from a result card."""
    text = card.get("text") or ""
    m = _CURRENT.search(text)
    if m:
        orig = _ORIGINAL.search(text)
        return float(m.group(1).replace(",", "")), (float(orig.group(1).replace(",", "")) if orig else None)
    # Drop the "Per night" figure and the taxes line, keep the remaining amounts.
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    amounts, skip_next = [], False
    for ln in lines:
        if re.fullmatch(r"per night", ln, re.I):
            skip_next = True
            continue
        if re.search(r"tax|charge|fee", ln, re.I):
            continue
        for a in _AED.findall(ln):
            if skip_next:
                skip_next = False
                continue
            amounts.append(float(a.replace(",", "")))
    if amounts:
        # With a discount the old and new totals both appear: the lower one is what you pay.
        return min(amounts), (max(amounts) if len(amounts) > 1 else None)
    headline = parse_money(card.get("price"))
    if headline and re.search(r"per night", text, re.I):
        return headline * nights, None   # only a per-night figure was shown
    return headline, None


def normalize(card: dict, checkin: str, checkout: str, nights: int) -> Optional[Offer]:
    if not card.get("name"):
        return None
    total, original = stay_total(card, nights)
    if not total:
        return None
    text = card.get("text") or ""
    taxes = _TAXES.search(card.get("taxes") or "") or _TAXES.search(text)
    fees_included: Optional[bool] = None
    if taxes:
        total += float(taxes.group(1).replace(",", ""))
        fees_included = True
    elif re.search(r"includes taxes", (card.get("taxes") or "") + text, re.I):
        fees_included = True
    url = card.get("url") or ""
    if url:  # strip tracking parameters, keep the dates so the link opens priced
        u = urlparse(url)
        url = (f"{u.scheme}://{u.netloc}{u.path}?checkin={checkin}&checkout={checkout}"
               f"&group_adults={parse_qs(u.query).get('group_adults', ['2'])[0]}&no_rooms=1&selected_currency=AED")
    return Offer(
        source=NAME, listing_id=listing_id_from_url(url or card["name"]), title=card["name"], url=url,
        kind=NIGHTLY, price_total_aed=round(total, 2), checkin=checkin, checkout=checkout, nights=nights,
        base_per_night_aed=None, fees_included=fees_included,
        # The page address often names the building even when the title doesn't
        # ("/hotel/ae/5242-tower-2-one-bed-low-floor-with-canal-view").
        text=" ".join(str(card.get(k, "")) for k in ("address", "unit")) + " " + urlparse(url).path.replace("-", " "),
        extra={"distance_m": distance_m(card.get("distance") or ""),
               "original_price": original if original and original > total else None},
    )


def fetch(ctx: Context, db_state: Optional[dict] = None) -> SourceResult:
    from .browser import browser_page, dismiss_cookie_banners

    res = SourceResult(source=NAME, ok=False)
    scfg = ctx.cfg["sources"]["booking"]
    guests = int(ctx.search.get("guests", 2))
    lat, lng = ctx.cfg["building"]["center"]["lat"], ctx.cfg["building"]["center"]["lng"]
    radius = float(scfg.get("radius_m", 250))
    errors: list[str] = []
    try:
        with browser_page(ctx) as page:
            for d, nights in ctx.stays:
                checkin, checkout = d.isoformat(), (d + timedelta(days=nights)).isoformat()
                seen_ids: set[str] = set()
                offset = 0
                for pg in range(int(scfg.get("max_pages", 3))):
                    page.goto(search_url(lat, lng, checkin, checkout, guests, offset), wait_until="domcontentloaded",
                              timeout=60_000)
                    res.requests_made += 1
                    dismiss_cookie_banners(page)
                    try:
                        page.wait_for_selector('[data-testid="property-card"]', timeout=20_000)
                    except Exception:  # noqa: BLE001
                        html = page.content()
                        if looks_blocked(200, html):
                            res.blocked = True
                            res.debug_files.append(ctx.save_debug(NAME, f"blocked-{checkin}", html))
                            raise RuntimeError("Booking.com showed a bot check")
                        res.debug_files.append(ctx.save_debug(NAME, f"nocards-{checkin}-{nights}n", html))
                        if pg == 0:
                            # The Marina always has listings near the towers: an empty first page means the
                            # search or the page changed. Never report that as success.
                            errors.append(f"{checkin} x{nights}: no property cards on the first page")
                        break
                    cards = page.evaluate(CARD_JS)
                    offers = [o for o in (normalize(c, checkin, checkout, nights) for c in cards) if o]
                    new = [o for o in offers if o.listing_id not in seen_ids]
                    seen_ids.update(o.listing_id for o in offers)
                    res.offers.extend(new)
                    far = max((o.extra.get("distance_m") or 0 for o in offers), default=0)
                    ctx.log(f"booking {checkin} x{nights} p{pg}: {len(cards)} cards, up to {far:.0f} m from the towers")
                    # Sorted by distance: stop once the page reaches beyond the building.
                    if not new or len(cards) < 15 or far > radius:
                        break
                    offset += len(cards)
                    ctx.pause()
                ctx.pause()
    except Exception as exc:  # noqa: BLE001
        errors.append(str(exc)[:300])
    res.ok = not errors or bool(res.offers)
    res.error = "; ".join(errors)
    return res
