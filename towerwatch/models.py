"""Data types shared by every source."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Optional

NIGHTLY = "nightly"   # a priced stay of N nights on given dates (Airbnb, Booking, Agoda, Bayut daily)
MONTHLY = "monthly"   # monthly rent listing
YEARLY = "yearly"     # yearly rent listing

CONFIRMED = "confirmed"   # text names 5242, or you pinned it
LIKELY = "likely"         # pin is right next to the towers, no other building named


@dataclass
class Offer:
    source: str
    listing_id: str
    title: str
    url: str
    kind: str                         # NIGHTLY | MONTHLY | YEARLY
    price_total_aed: float            # what the site quoted for the whole period (stay / month / year)
    checkin: Optional[str] = None     # YYYY-MM-DD for nightly offers
    checkout: Optional[str] = None
    nights: Optional[int] = None
    base_per_night_aed: Optional[float] = None   # headline nightly rate without fees, when known
    fees_included: Optional[bool] = None         # True if price_total_aed already includes fees/taxes
    bedrooms: Optional[float] = None             # 0 = studio
    tower: Optional[str] = None                  # "1", "2" or None
    lat: Optional[float] = None
    lng: Optional[float] = None
    text: str = ""                               # extra text used for building matching (address, description)
    raw_currency: str = "AED"
    match: Optional[str] = None                  # CONFIRMED | LIKELY (set by building matcher)
    match_reason: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def per_night_aed(self) -> Optional[float]:
        if self.kind != NIGHTLY:
            return None
        n = self.nights or 1
        return round(self.price_total_aed / n, 2)

    def to_row(self) -> dict:
        d = asdict(self)
        d.pop("extra", None)
        d["per_night_aed"] = self.per_night_aed
        return d


@dataclass
class SourceResult:
    source: str
    ok: bool
    offers: list[Offer] = field(default_factory=list)
    error: str = ""
    blocked: bool = False           # the site refused us (captcha / 403), as opposed to a code bug
    requests_made: int = 0
    debug_files: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
