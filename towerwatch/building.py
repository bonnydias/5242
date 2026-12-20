"""Decide whether a listing is in 5242 Tower 1 / Tower 2, and pull tower + bedroom info from text."""
from __future__ import annotations

import math
import re
from typing import Iterable, Optional

from .models import CONFIRMED, LIKELY, Offer

EARTH_R = 6_371_000.0


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_R * math.asin(math.sqrt(a))


def bbox(lat: float, lng: float, radius_m: float) -> tuple[float, float, float, float]:
    """(ne_lat, ne_lng, sw_lat, sw_lng) of a square box around a point."""
    dlat = radius_m / 111_320.0
    dlng = radius_m / (111_320.0 * math.cos(math.radians(lat)))
    return lat + dlat, lng + dlng, lat - dlat, lng - dlng


_TOWER_RES = [
    re.compile(r"\b52\s*(?:[|\-–/·]|\s[Il]\s)?\s*42\s*(?:tower|t)\s*[-#]?\s*(1|2|one|two)\b", re.I),
    re.compile(r"\b(?:tower|t)\s*[-#]?\s*(1|2|one|two)\b[^\n]{0,25}?\b52\s*(?:[|\-–/·]|\s[Il]\s)?\s*42\b", re.I),
    re.compile(r"\b52\s*(?:[|\-–/·]|\s[Il]\s)?\s*42\b[^\n]{0,30}?\btower\s*[-#]?\s*(1|2|one|two)\b", re.I),
]

_BED_RES = [
    (re.compile(r"\bstudio\b", re.I), 0.0),
]
_BED_NUM = re.compile(r"\b(\d)\s*(?:-|\s)?\s*(?:br|bhk|bed(?:room)?s?|b/r)\b", re.I)
_BED_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4}
_BED_WORD = re.compile(r"\b(one|two|three|four)[\s-]*bed(?:room)?s?\b", re.I)


def detect_tower(text: str) -> Optional[str]:
    for rx in _TOWER_RES:
        m = rx.search(text or "")
        if m:
            v = m.group(1).lower()
            return {"one": "1", "two": "2"}.get(v, v)
    return None


def detect_bedrooms(text: str) -> Optional[float]:
    text = text or ""
    m = _BED_NUM.search(text)
    if m:
        return float(m.group(1))
    m = _BED_WORD.search(text)
    if m:
        return float(_BED_WORDS[m.group(1).lower()])
    for rx, val in _BED_RES:
        if rx.search(text):
            return val
    return None


class BuildingMatcher:
    def __init__(self, building_cfg: dict):
        self.cfg = building_cfg
        self.center = (float(building_cfg["center"]["lat"]), float(building_cfg["center"]["lng"]))
        self.towers = [(float(t["lat"]), float(t["lng"])) for t in building_cfg.get("towers") or []] or [self.center]
        self.likely_radius = float(building_cfg.get("likely_radius_m", 75))
        self.max_bedrooms = building_cfg.get("max_bedrooms")
        self.keyword_res = [re.compile(k, re.I) for k in building_cfg.get("keywords", [])]
        names = building_cfg.get("neighbour_names", []) or []
        self.neighbour_res = [re.compile(r"\b" + re.escape(n) + r"\b", re.I) for n in names]
        self.pinned = {k: set(map(str, v or [])) for k, v in (building_cfg.get("pinned") or {}).items()}
        self.ignored = {k: set(map(str, v or [])) for k, v in (building_cfg.get("ignored") or {}).items()}

    def names_building(self, text: str) -> bool:
        return any(rx.search(text or "") for rx in self.keyword_res)

    def names_neighbour(self, text: str) -> Optional[str]:
        for rx in self.neighbour_res:
            m = rx.search(text or "")
            if m:
                return m.group(0)
        return None

    def distance_m(self, lat: Optional[float], lng: Optional[float]) -> Optional[float]:
        """Distance to the nearest of the two towers."""
        if not lat or not lng:
            return None
        return min(haversine_m(t[0], t[1], float(lat), float(lng)) for t in self.towers)

    def classify(self, offer: Offer) -> Offer | None:
        """Set offer.match / match_reason / tower / bedrooms. Return None if the listing is not ours."""
        lid = str(offer.listing_id)
        if lid in self.ignored.get(offer.source, set()):
            return None
        text = " ".join(x for x in (offer.title, offer.text) if x)
        if offer.tower is None:
            offer.tower = detect_tower(text)
        if offer.bedrooms is None:
            offer.bedrooms = detect_bedrooms(text)

        if lid in self.pinned.get(offer.source, set()):
            offer.match, offer.match_reason = CONFIRMED, "pinned by you"
            return offer
        if self.names_building(text):
            offer.match, offer.match_reason = CONFIRMED, "listing text names 5242"
            return offer
        dist = self.distance_m(offer.lat, offer.lng)
        if dist is None and (offer.extra or {}).get("distance_m") is not None:
            dist = float(offer.extra["distance_m"])   # e.g. Booking.com: "150 feet from map centre"
        if dist is not None and dist <= self.likely_radius:
            if self.names_neighbour(text):
                return None
            if self.max_bedrooms is not None and offer.bedrooms is not None and offer.bedrooms > float(self.max_bedrooms):
                return None
            offer.match = LIKELY
            offer.match_reason = f"map pin {dist:.0f} m from 5242, building not named (unverified)"
            return offer
        return None

    def filter(self, offers: Iterable[Offer]) -> list[Offer]:
        out = []
        for o in offers:
            c = self.classify(o)
            if c is not None:
                out.append(c)
        return out
