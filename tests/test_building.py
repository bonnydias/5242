from towerwatch.building import BuildingMatcher, detect_bedrooms, detect_tower, haversine_m
from towerwatch.models import CONFIRMED, LIKELY, NIGHTLY, Offer


def offer(title, text="", lat=None, lng=None, lid="1", source="airbnb"):
    return Offer(source=source, listing_id=lid, title=title, url="", kind=NIGHTLY, price_total_aed=500,
                 checkin="2026-12-21", nights=1, text=text, lat=lat, lng=lng)


def test_names_the_building_in_many_spellings(cfg):
    m = BuildingMatcher(cfg["building"])
    for t in ["Alluring 1BR w/ Marina View at 5242 T2 DubaiMarina", "Waterfront 1BR at 52 | 42 Tower 1",
              "Ritzy 3BR at 52|42 Tower 2", "GuestReady - Azure 5242 Marina Views", "52-42 tower studio",
              "Fifty Two Forty Two residence", "52 I 42 Tower by Emaar, Dubai Marina"]:
        assert m.classify(offer(t)).match == CONFIRMED, t


def test_does_not_match_other_numbers(cfg):
    m = BuildingMatcher(cfg["building"])
    for t in ["Unit 15242 Marina", "Call +971 52 4212345", "Marina Gate 1BR"]:
        assert m.classify(offer(t)) is None, t


def test_tower_detection():
    assert detect_tower("Elegant 1BR In 5242 Tower 1") == "1"
    assert detect_tower("Alluring 1BR w/ Marina View at 5242 T2 DubaiMarina") == "2"
    assert detect_tower("52|42 Tower Two, high floor") == "2"
    assert detect_tower("Tower 1 of 52|42") == "1"
    assert detect_tower("5242 Towers, Dubai Marina") is None


def test_bedroom_detection():
    assert detect_bedrooms("Charming 1BR Sea View") == 1
    assert detect_bedrooms("Luxe 3 bedroom apartment") == 3
    assert detect_bedrooms("Two-bedroom with assistant's room") == 2
    assert detect_bedrooms("Studio | Balcony") == 0
    assert detect_bedrooms("Lovely apartment") is None


def test_likely_match_by_map_pin_but_not_if_neighbour_named(cfg):
    m = BuildingMatcher(cfg["building"])
    lat, lng = cfg["building"]["center"]["lat"], cfg["building"]["center"]["lng"]
    # pins seen live on 2026-12-20 (Airbnb)
    got = m.classify(offer("New! Panoramic JBR Beach & Dubai Eye views", lat=25.0714, lng=55.1251))
    assert got.match == LIKELY and "unverified" in got.match_reason
    assert m.classify(offer("FIRST CLASS | 2BR | Marina Skyline Serenity", lat=25.0706, lng=55.1261)).match == LIKELY
    assert m.classify(offer("VIP Apartments Marina Dubai", lat=25.07071, lng=55.1267)) is None          # ~100 m east
    assert m.classify(offer("Deluxe Marina City View Room", lat=25.07216, lng=55.12547)) is None       # ~95 m north
    assert m.classify(offer("Luxury 5BR Marina View", lat=25.0712, lng=55.1251)) is None               # no 5BRs in 5242
    assert m.classify(offer("Bright 1BR in Marina Gate", lat=lat, lng=lng)) is None


def test_pinned_and_ignored(cfg):
    cfg["building"]["pinned"] = {"airbnb": ["777"]}
    cfg["building"]["ignored"] = {"airbnb": ["888"]}
    m = BuildingMatcher(cfg["building"])
    assert m.classify(offer("No building name here", lid="777")).match == CONFIRMED
    assert m.classify(offer("5242 Tower 1 but wrong building", lid="888")) is None


def test_haversine():
    assert 105 < haversine_m(25.0757, 55.13, 25.0767, 55.13) < 117
