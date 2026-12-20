"""Source registry. Each source exposes fetch(ctx, db_state) -> SourceResult."""
from __future__ import annotations

from . import agoda, airbnb, booking
from .portals import make_fetch

REGISTRY = {
    "airbnb": airbnb.fetch,
    "booking": booking.fetch,
    "agoda": agoda.fetch,
    "bayut": make_fetch("bayut"),
    "propertyfinder": make_fetch("propertyfinder"),
    "dubizzle": make_fetch("dubizzle"),
}

# Short-stay sources are priced per check-in date; portals list standing prices.
DATED_SOURCES = {"airbnb", "booking", "agoda"}
