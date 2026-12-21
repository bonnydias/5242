"""Parser tests on synthetic pages shaped like each site's embedded data.

When a site changes its markup, save a real page into tests/fixtures/ and add a test here
(that is what /fix-source does).
"""
import json
from pathlib import Path

from towerwatch.models import MONTHLY, NIGHTLY, YEARLY
from towerwatch.sources import agoda, airbnb, booking
from towerwatch.sources.base import extract_json_blobs, parse_money
from towerwatch.sources.portals import (bayut_offer, dubizzle_offer, is_bayut_hit, is_dubizzle_listing,
                                        is_pf_property, parse_page, pf_offer)

FIX = Path(__file__).parent / "fixtures"


def test_parse_money():
    assert parse_money("AED 1,234") == 1234
    assert parse_money("1 234 AED") == 1234
    assert parse_money("د.إ 350") == 350
    assert parse_money("+AED 45 taxes and fees") == 45
    assert parse_money(None) is None and parse_money("free") is None


def test_extract_json_blobs_handles_window_state_and_next_data():
    html = ('<script>window.state = {"a": {"b": "x}y"}, "c": [1, 2]};</script>'
            '<script id="__NEXT_DATA__" type="application/json">{"props": {"n": 1}}</script>'
            '<script type="application/ld+json">{"@type": "ItemList"}</script>')
    blobs = extract_json_blobs(html)
    assert {"a": {"b": "x}y"}, "c": [1, 2]} in blobs and {"props": {"n": 1}} in blobs and len(blobs) == 3


def test_bayut_page():
    hits = [
        {"externalID": "7450385", "price": 120000, "rentFrequency": "yearly", "purpose": "for-rent", "rooms": 1,
         "title": "Bluewaters View | Furnished", "geography": {"lat": 25.0761, "lng": 55.1297},
         "location": [{"name": "UAE"}, {"name": "Dubai"}, {"name": "Dubai Marina"}, {"name": "5242 Towers"},
                      {"name": "5242 Tower 1"}], "furnishingStatus": "furnished", "area": 70.5},
        {"externalID": "7450386", "price": 13500, "rentFrequency": "monthly", "purpose": "for-rent", "rooms": 2,
         "title": "Monthly 2BR", "location": [{"name": "5242 Towers"}, {"name": "5242 Tower 2"}]},
        {"externalID": "7450387", "price": 380, "rentFrequency": "daily", "purpose": "for-rent", "rooms": 0,
         "title": "Studio daily", "location": [{"name": "5242 Towers"}]},
    ]
    html = "<script>window.state = " + json.dumps({"algolia": {"content": {"hits": hits}}}) + ";</script>"
    offers = sorted(parse_page(html, is_bayut_hit, bayut_offer, "yearly"), key=lambda o: o.listing_id)
    assert [(o.kind, o.price_total_aed) for o in offers] == [(YEARLY, 120000), (MONTHLY, 13500), (NIGHTLY, 380)]
    assert "5242 Tower 1" in offers[0].text and offers[0].url.endswith("details-7450385.html")
    assert offers[2].per_night_aed == 380 and offers[2].extra["listed_rate"]


def test_property_finder_next_data():
    data = {"props": {"pageProps": {"searchResult": {"listings": [
        {"listing_type": "property", "property": {
            "id": "12345678", "title": "Sea view 1BR", "bedrooms": "1",
            "price": {"value": 95000, "currency": "AED", "period": "yearly"},
            "location": {"full_name": "5242 Tower 1, 5242 Towers, Dubai Marina, Dubai",
                         "coordinates": {"lat": 25.076, "lon": 55.13}},
            "share_url": "https://www.propertyfinder.ae/en/plp/rent/apartment-12345678.html"}},
        {"listing_type": "property", "property": {
            "id": "12345679", "title": "Studio monthly", "bedrooms": "studio",
            "price": {"value": 8500, "currency": "AED", "period": "monthly"},
            "location": {"full_name": "5242 Tower 2, 5242 Towers, Dubai Marina, Dubai"}, "share_url": "/en/plp/x.html"}},
    ]}}}}
    html = f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>'
    offers = sorted(parse_page(html, is_pf_property, pf_offer, "yearly"), key=lambda o: o.listing_id)
    assert [(o.kind, o.price_total_aed, o.bedrooms) for o in offers] == [(YEARLY, 95000, 1.0), (MONTHLY, 8500, 0.0)]
    assert offers[1].url.startswith("https://www.propertyfinder.ae/")


def test_dubizzle_listing_with_and_without_period():
    hits = [{"objectID": "a1", "name": {"en": "Furnished 1BR 5242 Tower 1"}, "price": 7000,
             "absolute_url": {"en": "/property-for-rent/x/"}, "rental_period": "monthly", "bedrooms": 1,
             "building": {"en": "5242 Tower 1"}},
            {"objectID": "a2", "name": "Daily studio 5242", "price": 350, "absolute_url": "https://dubai.dubizzle.com/y/"}]
    html = '<script id="__NEXT_DATA__" type="application/json">' + json.dumps({"hits": hits}) + "</script>"
    offers = sorted(parse_page(html, is_dubizzle_listing, dubizzle_offer, "short_term"), key=lambda o: o.listing_id)
    assert [(o.kind, o.price_total_aed) for o in offers] == [(MONTHLY, 7000), (NIGHTLY, 350)]
    assert offers[0].url == "https://dubai.dubizzle.com/property-for-rent/x/"


def test_airbnb_normalize_pyairbnb_shape():
    item = {"room_id": 1187561464457919343, "name": "Alluring 1BR w/ Marina View at 5242 T2 DubaiMarina",
            "title": "Apartment in Dubai", "coordinates": {"latitude": 25.0763, "longitud": 55.1302},
            "price": {"unit": {"qualifier": "for 1 night", "amount": 512.0, "curency_symbol": "AED"},
                      "total": {}, "break_down": [
                          {"description": "1 night x AED 420", "amount": 420.0, "currency": "AED"},
                          {"description": "Cleaning fee", "amount": 60.0, "currency": "AED"},
                          {"description": "Airbnb service fee", "amount": 32.0, "currency": "AED"}]}}
    o = airbnb.normalize(item, "2026-12-21", "2026-12-22", 1)
    assert o.price_total_aed == 512 and o.base_per_night_aed == 420 and o.fees_included  # 512 - 60 - 32
    # Real shape seen on 2026-12-20: discounted price "for 1 night", breakdown has the pre-discount rate.
    live = dict(item, price={"unit": {"qualifier": "for 1 night", "amount": 1060.0, "discount": 901.0},
                             "total": {}, "break_down": [
                                 {"description": "1 night x AED 1,059.25", "amount": 1059.25},
                                 {"description": "Special offer", "amount": -159.12},
                                 {"description": "Price after discount", "amount": 900.13}]})
    o = airbnb.normalize(live, "2027-01-13", "2027-01-14", 1)
    assert o.price_total_aed == 901 and o.base_per_night_aed is None and o.fees_included
    assert o.extra["original_price"] == 1060
    assert o.lat == 25.0763 and o.lng == 55.1302 and "rooms/1187561464457919343" in o.url
    multi = dict(item, price={"unit": {"qualifier": "night", "amount": 400.0}, "total": {}, "break_down": []})
    assert airbnb.normalize(multi, "2026-12-21", "2026-12-24", 3).price_total_aed == 1200
    multi_disc = dict(item, price={"unit": {"qualifier": "night", "amount": 450.0, "discount": 400.0},
                                   "total": {}, "break_down": []})
    md = airbnb.normalize(multi_disc, "2026-12-21", "2026-12-24", 3)
    assert md.price_total_aed == 1200 and md.extra["original_price"] == 1350
    assert airbnb.normalize({"room_id": 1, "price": {}}, "a", "b", 1) is None
    # Live shapes seen 2026-12-20: "AED 2,045 for 3 nights" and "AED 15,733 monthly, originally AED 19,984"
    three = dict(item, price={"unit": {"qualifier": "for 3 nights", "amount": 2872.0, "discount": 2045.0},
                              "total": {}, "break_down": []})
    o3 = airbnb.normalize(three, "2027-01-19", "2027-01-22", 3)
    assert o3.price_total_aed == 2045 and o3.per_night_aed == 681.67 and o3.kind == NIGHTLY
    assert o3.extra["original_price"] == 2872          # for the 3-night stay, not multiplied again
    from towerwatch.alerts import _was
    assert _was(o3) == " (was AED 957)"                 # 2,872 / 3 per night
    month = dict(item, price={"unit": {"qualifier": "monthly", "amount": 19984.0, "discount": 15733.0},
                              "total": {}, "break_down": []})
    om = airbnb.normalize(month, "2027-01-10", "2027-02-09", 30)
    assert om.kind == MONTHLY and om.price_total_aed == 15733 and om.nights == 30


def test_booking_card_multi_night_uses_stay_total():
    # Card text captured live on 2026-12-20 (3 nights, 13-16 Jan 2027)
    card = {"name": "Sea View 2BD in new 52 42 tower Dubai Marina",
            "url": "https://www.booking.com/hotel/ae/sea-view-2bd-in-new-52-42-tower.en-gb.html?aid=1&label=x",
            "price": "AED\xa0951", "taxes": "", "address": "Dubai Marina, Dubai (Beach & Coast)",
            "distance": "150 feet from map centre",
            "text": ("Sea View 2BD in new 52 42 tower Dubai Marina\nScored 9.0\nTwo-Bedroom Apartment\n"
                     "Entire apartment • 2 bedrooms • 2 bathrooms\nPer night\nAED\xa0951\nAED\xa03,800\n"
                     "AED\xa03,208\nOriginal price AED\xa03,800. Current price AED\xa03,208.\n3 nights, 2 adults")}
    o = booking.normalize(card, "2027-01-13", "2027-01-16", 3)
    assert o.price_total_aed == 3208 and o.per_night_aed == 1069.33      # not 951 / 3 = 317
    assert o.extra["original_price"] == 3800 and o.extra["distance_m"] == 45.7
    assert "aid=" not in o.url and "checkin=2027-01-13" in o.url and o.listing_id == "sea-view-2bd-in-new-52-42-tower"


def test_booking_card_without_discount_or_per_night():
    card = {"name": "Sleek 1BR at 5242 Tower 1 Dubai Marina", "url": "https://www.booking.com/hotel/ae/sleek.en-gb.html",
            "price": "AED 355", "taxes": "+AED 40 taxes and fees", "distance": "0.1 km from centre",
            "text": "Sleek 1BR at 5242 Tower 1\n1 night, 2 adults\nAED 355\n+AED 40 taxes and fees"}
    o = booking.normalize(card, "2026-12-21", "2026-12-22", 1)
    assert o.price_total_aed == 395 and o.fees_included and o.extra["distance_m"] == 100
    only_per_night = dict(card, price="AED 400", taxes="", text="Sleek\nPer night\nAED 400\n2 nights, 2 adults")
    assert booking.normalize(only_per_night, "2026-12-21", "2026-12-23", 2).price_total_aed == 800


def test_booking_distance_counts_as_map_pin(cfg):
    from towerwatch.building import BuildingMatcher
    m = BuildingMatcher(cfg["building"])
    near = booking.normalize({"name": "Lovely 1BD canal view apartment in Dubai Marina", "url": "", "price": "AED 700",
                              "distance": "150 feet from map centre", "text": "1 night\nAED 700"}, "a", "b", 1)
    far = booking.normalize({"name": "Cosy 1BR in Dubai Marina", "url": "", "price": "AED 700",
                             "distance": "600 feet from map centre", "text": "1 night\nAED 700"}, "a", "b", 1)
    assert m.classify(near).match == "likely" and m.classify(far) is None
    assert m.classify(booking.normalize({"name": "52 I 42 Tower by Emaar, Dubai Marina", "url": "", "price": "AED 656",
                                         "distance": "", "text": "AED 656"}, "a", "b", 1)).match == "confirmed"


def test_agoda_card_price_and_offer():
    # card fields as seen live on 2026-12-20 (Agoda showed USD although AED was asked for)
    card = {"name": "Sea View 2BD in new 52 42 tower Dubai Marina", "final": "USD\xa0350",
            "label": "Per night before taxes USD\xa0350", "text": ""}
    assert agoda.card_price_aed(card) == 1285.38                      # 350 x 3.6725 peg
    assert agoda.card_price_aed({"final": "AED 410", "label": "", "text": ""}) == 410
    assert agoda.card_price_aed({"final": "", "label": "", "text": "Sold out"}) is None
    o = agoda.make_offer("32680189", card["name"], 400.0, "2027-01-13", "2027-01-16", 3, 5)
    assert o.price_total_aed == 1260 and o.per_night_aed == 420 and o.fees_included is False
    assert "selectedproperty=32680189" in o.url and "VAT" in o.extra["note"]


def test_agoda_discovery_keeps_only_5242_names(cfg, monkeypatch):
    from pathlib import Path
    from towerwatch.building import BuildingMatcher
    from towerwatch.sources.base import Context
    feed = {"SuggestionList": [
        {"Name": "The 5242 Tower 1 Dubai Marina - AL Maraseem", "ObjectID": 32885899},
        {"Name": "Sea View 3Bedroom In 52/42 Tower in Dubai Marina", "ObjectID": 32915064},
        {"Name": "Marina Gate 2 - Two Bedroom", "ObjectID": 111}]}
    monkeypatch.setattr(agoda, "http_get", lambda url, ctx, accept_json=False: (200, json.dumps(feed)))
    ctx = Context(cfg=cfg, matcher=BuildingMatcher(cfg["building"]), stays=[], debug_dir=Path("/tmp"))
    state = {}
    props = agoda.discover(ctx, state)
    assert set(props) == {"32885899", "32915064"} and "agoda_props" in state


def test_agoda_picks_stays_across_lengths(cfg):
    from datetime import date
    from pathlib import Path
    from towerwatch.building import BuildingMatcher
    from towerwatch.sources.base import Context
    d = date(2026, 12, 20)
    stays = [(d, 1), (date(2026, 12, 21), 1), (date(2026, 12, 22), 1), (d, 2), (d, 3), (date(2026, 12, 21), 3)]
    ctx = Context(cfg=cfg, matcher=BuildingMatcher(cfg["building"]), stays=stays, debug_dir=Path("/tmp"))
    # furthest date of each length first (near dates are often booked out), then the nearest
    assert agoda._pick_stays(ctx, 4) == [(date(2026, 12, 22), 1), (d, 2), (date(2026, 12, 21), 3), (d, 1)]


def test_property_finder_weekly_counts_per_night():
    from towerwatch.sources.portals import pf_offer
    o = pf_offer({"id": "1", "title": "Weekly 1BR", "price": {"value": 3500, "period": "weekly"},
                  "location": {"full_name": "5242 Tower 1, 5242, Dubai Marina"}}, "weekly")
    assert o.nights == 7 and o.per_night_aed == 500


def test_saved_real_pages_still_parse():
    """Real pages saved by /fix-source live in tests/fixtures/<source>-*.html with an expected count."""
    for meta in FIX.glob("*.expected.json"):
        exp = json.loads(meta.read_text())
        html = (FIX / exp["file"]).read_text(encoding="utf-8")
        from towerwatch.sources import portals
        pred, build = portals.SPECS[exp["source"]]
        offers = parse_page(html, pred, build, exp.get("period", "yearly"))
        assert len(offers) >= exp["min_listings"], meta.name


def test_booking_url_slug_confirms_building(cfg):
    from towerwatch.building import BuildingMatcher
    card = {"name": "Vacationer Holiday Homes I Elegant 1 Bed I Canal Views", "price": "AED 1,930",
            "url": "https://www.booking.com/hotel/ae/5242-tower-2-one-bed-low-floor-with-canal-view.en-gb.html?aid=1",
            "text": "2 nights, 2 adults\nAED 1,930"}
    o = BuildingMatcher(cfg["building"]).classify(booking.normalize(card, "2027-01-08", "2027-01-10", 2))
    assert o.match == "confirmed" and o.tower == "2"
