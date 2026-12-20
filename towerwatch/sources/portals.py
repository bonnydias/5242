"""UAE property portals: Bayut, Property Finder, Dubizzle.

All three render their search results server-side and embed the listing data as JSON in the page
(window.state / __NEXT_DATA__ / Algolia state). We read that JSON instead of CSS classes, which
survives redesigns much better.
"""
from __future__ import annotations

from typing import Any, Callable, Optional

from ..models import MONTHLY, NIGHTLY, YEARLY, Offer, SourceResult
from .base import Context, extract_json_blobs, first, http_get, looks_blocked, parse_money, walk

FREQ = {"daily": NIGHTLY, "day": NIGHTLY, "weekly": NIGHTLY, "week": NIGHTLY,
        "monthly": MONTHLY, "month": MONTHLY, "yearly": YEARLY, "year": YEARLY, "annually": YEARLY}


def _en(v: Any) -> str:
    """Portals often store text as {"en": "...", "ar": "..."}."""
    if isinstance(v, dict):
        return str(v.get("en") or v.get("value") or next(iter(v.values()), ""))
    return "" if v is None else str(v)


def _offer_for_period(source: str, lid: str, title: str, url: str, price: float, period: str,
                      **kw) -> Optional[Offer]:
    kind = FREQ.get((period or "").lower())
    if not kind or not price:
        return None
    nights = None
    if kind == NIGHTLY:
        nights = 7 if (period or "").lower().startswith("week") else 1
        kw.setdefault("fees_included", None)
        kw.setdefault("extra", {})["listed_rate"] = True  # a listed daily rate, not priced for specific dates
    return Offer(source=source, listing_id=str(lid), title=title, url=url, kind=kind,
                 price_total_aed=float(price), nights=nights, **kw)


# ------------------------------------------------------------------ Bayut
def is_bayut_hit(d: dict) -> bool:
    return "externalID" in d and isinstance(d.get("price"), (int, float)) and (
        "rentFrequency" in d or "purpose" in d) and isinstance(d.get("location"), list)


def bayut_offer(d: dict, default_period: str) -> Optional[Offer]:
    locs = [_en(l.get("name")) for l in d.get("location", []) if isinstance(l, dict)]
    rooms = d.get("rooms")
    geo = d.get("geography") or {}
    title = _en(d.get("title"))
    return _offer_for_period(
        "bayut", str(d["externalID"]), title,
        f"https://www.bayut.com/property/details-{d['externalID']}.html",
        float(d["price"]), d.get("rentFrequency") or default_period,
        bedrooms=float(rooms) if isinstance(rooms, (int, float)) else None,
        lat=geo.get("lat"), lng=geo.get("lng"),
        text=" / ".join(locs) + f" {_en(d.get('furnishingStatus'))}",
        extra={"area_sqm": d.get("area"), "furnishing": d.get("furnishingStatus")})


# ------------------------------------------------------------------ Property Finder
def is_pf_property(d: dict) -> bool:
    p = d.get("price")
    return isinstance(p, dict) and "value" in p and ("period" in p or "currency" in p) and "id" in d and (
        "location" in d or "share_url" in d or "bedrooms" in d)


def pf_offer(d: dict, default_period: str) -> Optional[Offer]:
    price = d["price"]
    loc = d.get("location") or {}
    coords = loc.get("coordinates") or {}
    beds = str(d.get("bedrooms") or "").lower()
    bedrooms = 0.0 if beds.startswith("studio") else (float(beds) if beds.replace(".", "").isdigit() else None)
    url = d.get("share_url") or first(d, "links.share", "url", default="")
    if url and url.startswith("/"):
        url = "https://www.propertyfinder.ae" + url
    return _offer_for_period(
        "propertyfinder", str(d["id"]), _en(d.get("title")), url,
        parse_money(price.get("value")) or 0, price.get("period") or default_period,
        bedrooms=bedrooms, lat=coords.get("lat"), lng=coords.get("lon") or coords.get("lng"),
        text=f"{_en(loc.get('full_name'))} {_en(loc.get('name'))} {d.get('furnished', '')}",
        extra={"size": d.get("size"), "furnished": d.get("furnished")})


# ------------------------------------------------------------------ Dubizzle
_DBZ_PERIOD_KEYS = ("rental_period", "rent_period", "rentFrequency", "frequency", "period", "price_period")


def is_dubizzle_listing(d: dict) -> bool:
    return isinstance(d.get("price"), (int, float)) and ("absolute_url" in d or "objectID" in d) and (
        "name" in d or "title" in d)


def dubizzle_offer(d: dict, default_period: str) -> Optional[Offer]:
    period = ""
    for k in _DBZ_PERIOD_KEYS:
        if d.get(k):
            period = _en(d[k]).lower()
            break
    price = float(d["price"])
    if not period:
        # Heuristic when the period field is missing: listed so the report can show it is a guess.
        if default_period == "short_term":
            period = "daily" if price < 3_000 else "monthly"
        else:
            period = "yearly" if price >= 30_000 else "monthly"
    url = _en(d.get("absolute_url"))
    if url.startswith("/"):
        url = "https://dubai.dubizzle.com" + url
    geo = d.get("_geoloc") or {}
    if isinstance(geo, list):
        geo = geo[0] if geo else {}
    beds = d.get("bedrooms")
    text = " ".join(_en(d.get(k)) for k in ("building", "neighborhood", "location", "description_short") if d.get(k))
    return _offer_for_period(
        "dubizzle", str(d.get("objectID") or d.get("uuid") or d.get("id") or url), _en(d.get("name") or d.get("title")),
        url, price, period, bedrooms=float(beds) if isinstance(beds, (int, float)) else None,
        lat=geo.get("lat"), lng=geo.get("lng"), text=text)


# ------------------------------------------------------------------ shared fetch
def parse_page(html: str, predicate: Callable[[dict], bool], build: Callable[[dict, str], Optional[Offer]],
               default_period: str) -> list[Offer]:
    offers: dict[str, Offer] = {}
    for blob in extract_json_blobs(html):
        for d in walk(blob):
            try:
                if predicate(d):
                    o = build(d, default_period)
                    if o:
                        offers.setdefault(f"{o.listing_id}|{o.kind}", o)
            except (KeyError, TypeError, ValueError):
                continue
    return list(offers.values())


def page_url(name: str, url: str, page: int) -> str:
    """URL of result page N (1-based) for each portal's pagination scheme."""
    if page <= 1:
        return url
    if name == "bayut":  # /5242-towers/page-2/?rent_frequency=yearly
        base, _, query = url.partition("?")
        return base.rstrip("/") + f"/page-{page}/" + (f"?{query}" if query else "")
    return url + ("&" if "?" in url else "?") + f"page={page}"


def page_count(html: str) -> int | None:
    """Total result pages when the page says so (Property Finder: searchResult.meta.page_count)."""
    for blob in extract_json_blobs(html):
        for d in walk(blob):
            if isinstance(d.get("page_count"), int) and "total_count" in d:
                return d["page_count"]
            if isinstance(d.get("nbPages"), int) and "nbHits" in d:  # Algolia (Bayut, Dubizzle)
                return d["nbPages"]
    return None


SPECS = {
    "bayut": (is_bayut_hit, bayut_offer),
    "propertyfinder": (is_pf_property, pf_offer),
    "dubizzle": (is_dubizzle_listing, dubizzle_offer),
}


def make_fetch(name: str):
    predicate, build = SPECS[name]

    def fetch(ctx: Context, db_state: Optional[dict] = None) -> SourceResult:
        res = SourceResult(source=name, ok=False)
        scfg = ctx.cfg["sources"][name]
        urls: dict = scfg.get("urls", {})
        max_pages = int(scfg.get("max_pages", 1))
        errors = []
        for i, (period, url) in enumerate(urls.items()):
            seen: set[str] = set()
            pages = max_pages
            pg = 1
            while pg <= pages:
                try:
                    status, html = http_get(page_url(name, url, pg), ctx)
                    res.requests_made += 1
                    if looks_blocked(status, html):
                        res.blocked = True
                        res.debug_files.append(ctx.save_debug(name, f"blocked-{period}", html))
                        errors.append(f"{period}: blocked (HTTP {status})")
                        break
                    if status >= 400:
                        res.debug_files.append(ctx.save_debug(name, f"http{status}-{period}", html))
                        errors.append(f"{period}: HTTP {status}")
                        break
                    offers = [o for o in parse_page(html, predicate, build, period)
                              if f"{o.listing_id}|{o.kind}" not in seen]
                    if pg == 1:
                        pc = page_count(html)
                        pages = min(max_pages, pc) if pc else max_pages
                        if not offers:
                            res.debug_files.append(ctx.save_debug(name, f"empty-{period}", html))
                            res.notes.append(f"{period}: page loaded but no listings parsed (0 listings, or layout changed)")
                    seen.update(f"{o.listing_id}|{o.kind}" for o in offers)
                    res.offers.extend(offers)
                    ctx.log(f"{name} {period} p{pg}: {len(offers)} listings")
                    if not offers:
                        break
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{period} p{pg}: {exc}")
                    break
                pg += 1
                if pg <= pages:
                    ctx.pause()
            if i < len(urls) - 1:
                ctx.pause()
        res.ok = len(errors) < max(len(urls), 1) or bool(res.offers)
        res.error = "; ".join(errors)
        return res

    fetch.__name__ = f"fetch_{name}"
    return fetch

