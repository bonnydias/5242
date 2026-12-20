"""Airbnb: map-box search around the towers for each planned check-in date.

Airbnb has no public API. This uses the open-source `pyairbnb` library, which calls the same
StaysSearch endpoint the airbnb.com map uses. No login, no account: only public search results.
"""
from __future__ import annotations

import re
import time
import warnings
from datetime import timedelta
from typing import Any, Optional

from ..building import bbox
from ..models import MONTHLY, NIGHTLY, Offer, SourceResult
from .base import Blocked, Context, first

NAME = "airbnb"


def _hash(ctx: Context, db_state: Optional[dict]) -> str:
    """StaysSearch operation hash, refreshed at most every 12 h (it changes when Airbnb deploys)."""
    cached = (db_state or {}).get("airbnb_hash")
    if cached and time.time() - cached.get("at", 0) < 12 * 3600:
        return cached["value"]
    try:
        from pyairbnb.search import fetch_stays_search_hash  # type: ignore
        value = fetch_stays_search_hash(proxy_url=ctx.proxy)
        if db_state is not None:
            db_state["airbnb_hash"] = {"value": value, "at": time.time()}
        return value
    except Exception as exc:  # noqa: BLE001
        ctx.log(f"airbnb: could not refresh search hash ({exc}); using library default")
        return ""


def normalize(item: dict, checkin: str, checkout: str, nights: int) -> Optional[Offer]:
    """Turn one pyairbnb search result into an Offer."""
    room_id = item.get("room_id")
    if not room_id:
        return None
    price = item.get("price") or {}
    unit = price.get("unit") or {}
    total = (price.get("total") or {}).get("amount") or 0
    discounted = unit.get("discount")
    headline = unit.get("amount") or 0
    qualifier = str(unit.get("qualifier") or "").lower()

    # "AED 2,045 for 3 nights" / "AED 15,733 monthly" are prices for the whole stay. Only a bare
    # per-night headline ("AED 400 night") on a multi-night search has to be multiplied out.
    per_night_label = (not total and nights > 1 and "night" in qualifier
                       and "for" not in qualifier and "total" not in qualifier)
    factor = nights if per_night_label else 1
    amount = float(total or (float(discounted or headline or 0) * factor))
    if amount <= 0:
        return None

    # Airbnb shows the price "for N nights" with cleaning and service fees folded in (its default
    # total-price display). The "N nights x" breakdown line is the PRE-discount rate, so it is not
    # used as a base rate. A base rate is only known when fees appear as separate lines.
    fee_sum = 0.0
    for line in price.get("break_down") or []:
        if re.search(r"service fee|cleaning fee|taxes", str(line.get("description", "")), re.I):
            fee_sum += float(line.get("amount") or 0)
    base = (amount - fee_sum) / nights if fee_sum > 0 else None
    fees_included = True if (fee_sum > 0 or "total" in qualifier or qualifier.startswith("for ")) else None
    # Pre-discount price for the same stay ("originally AED 2,872" for 3 nights), when Airbnb shows one.
    original = float(headline) * factor if discounted and headline else None
    if original is not None and original <= amount:
        original = None

    coords = item.get("coordinates") or {}
    name = item.get("name") or ""
    title = item.get("title") or ""
    sc = item.get("structuredContent") or {}
    sc_text = " ".join(str(v) for v in _strings(sc))[:400]
    return Offer(
        source=NAME, listing_id=str(room_id), title=name or title,
        url=f"https://www.airbnb.com/rooms/{room_id}?check_in={checkin}&check_out={checkout}&currency=AED",
        kind=MONTHLY if nights >= 28 else NIGHTLY, price_total_aed=round(amount, 2), checkin=checkin, checkout=checkout, nights=nights,
        base_per_night_aed=round(base, 2) if base else None, fees_included=fees_included,
        lat=coords.get("latitude") or None, lng=coords.get("longitud") or coords.get("longitude") or None,
        text=f"{title} {sc_text}",
        extra={"rating": item.get("rating"), "original_price": round(original, 2) if original else None},
    )


def _strings(obj: Any):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings(v)


def _search(pyairbnb, ctx: Context, res: SourceResult, box: tuple, zoom: int, guests: int, op_hash: str,
            checkin: str, checkout: str, nights: int) -> int:
    ne_lat, ne_lng, sw_lat, sw_lng = box
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        kwargs = dict(currency="AED", language="en", adults=guests, proxy_url=ctx.proxy)
        if op_hash:
            kwargs["hash"] = op_hash
        items = pyairbnb.search_all(checkin, checkout, ne_lat, ne_lng, sw_lat, sw_lng, zoom, **kwargs)
    res.requests_made += 1
    for it in items:
        o = normalize(it, checkin, checkout, nights)
        if o:
            res.offers.append(o)
    ctx.log(f"airbnb {checkin} x{nights} nights: {len(items)} listings in map box")
    return len(items)


def fetch(ctx: Context, db_state: Optional[dict] = None) -> SourceResult:
    res = SourceResult(source=NAME, ok=False)
    try:
        import pyairbnb  # type: ignore
    except ImportError:
        res.error = "pyairbnb is not installed (pip install -r requirements.txt)"
        return res

    b = ctx.cfg["building"]
    scfg = ctx.cfg["sources"]["airbnb"]
    box = bbox(b["center"]["lat"], b["center"]["lng"], float(b["search_radius_m"]))
    zoom = int(scfg.get("zoom", 16))
    guests = int(ctx.search.get("guests", 2))
    op_hash = _hash(ctx, db_state)

    # Short stays for this run, plus 1-month stays every few hours.
    jobs = [(d, n) for d, n in ctx.stays]
    m = scfg.get("monthly") or {}
    last_m = (db_state or {}).get("airbnb_monthly_at", 0)
    monthly_due = m.get("enabled") and time.time() - last_m >= float(m.get("every_minutes", 360)) * 60 - 30
    if monthly_due and ctx.stays:
        today = min(d for d, _ in ctx.stays)
        jobs += [(today + timedelta(days=int(k)), int(m.get("nights", 30))) for k in m.get("start_in_days", [3, 14, 30])]

    errors = []
    seen = 0
    monthly_ok = False
    for i, (d, nights) in enumerate(jobs):
        checkin, checkout = d.isoformat(), (d + timedelta(days=nights)).isoformat()
        try:
            seen += _search(pyairbnb, ctx, res, box, zoom, guests, op_hash, checkin, checkout, nights)
            if nights >= 28:
                monthly_ok = True
        except Exception as exc:  # noqa: BLE001
            msg = str(exc)
            errors.append(f"{checkin} x{nights}: {msg[:200]}")
            if any(x in msg for x in ("403", "429", "captcha", "blocked")):
                res.blocked = True
            ctx.save_debug(NAME, f"error-{checkin}-{nights}n", msg)
            if res.blocked:
                break
        if i < len(jobs) - 1:
            ctx.pause()
    if monthly_ok and db_state is not None:
        db_state["airbnb_monthly_at"] = time.time()
    res.ok = not errors or bool(res.offers)
    res.error = "; ".join(errors)
    res.notes.append(f"{seen} map results across {len(jobs)} searches"
                     + (" (incl. 1-month stays)" if monthly_due else ""))
    if seen == 0 and not errors:
        res.notes.append("map box returned nothing - check building.center with `python -m towerwatch calibrate`")
    return res
