"""Tests for hazardwise/address/parse.py and grid.py (plumbing; these always run)."""
import json

import pytest

from hazardwise.address.grid import TownshipGrid, corners_of
from hazardwise.address.parse import expand_street, normalize_postal, parse


@pytest.mark.parametrize("text,kind,cleaned", [
    ("52137 Range Road 222, Strathcona County, AB", "rural_grid",
     "52137 Range Road 222, Strathcona County, AB"),
    ("52137 RGE RD 222 Strathcona County AB T8B 1A1", "rural_grid",
     "52137 Range Road 222, Strathcona County, AB"),
    ("5-123 macleod trl sw, calgary ab t2g 2l7", "civic", "123 Macleod Trail SW, Calgary, AB"),
    ("#304 10123 99 st nw, Edmonton, Alberta", "civic", "10123 99 Street NW, Edmonton, AB"),
    ("Connaught Drive, Jasper, AB", "street", "Connaught Drive, Jasper, AB"),
    ("PO Box 45, General Delivery, Jasper AB T0E 1E0", "locality", "Jasper, AB"),
    ("T0A 1N1", "postal_only", "T0A 1N1"),
    ("NE-16-74-20-W4", "lld", ""),
    ("53.5461, -113.4938", "coords", "53.5461, -113.4938"),
])
def test_kind_and_cleaned_text(text, kind, cleaned):
    a = parse(text)
    assert (a.kind, a.cleaned) == (kind, cleaned)


def test_mailing_parts_removed_and_reported():
    a = parse("RR 2 Site 5 Box 12, 23017 Twp Rd 534, Sturgeon County, Alberta T8T 1N1")
    assert a.removed == ["RR 2", "Site 5", "Box 12"]
    assert a.rural.road_kind == "township" and (a.rural.prefix, a.rural.units) == (230, 17)
    assert any("mailing" in c for c in a.changes)


def test_rr_after_a_rural_number_is_a_range_road_not_a_rural_route():
    a = parse("52137 R.R. 222, Strathcona County, AB")
    assert a.kind == "rural_grid" and a.rural.road == 222 and a.removed == []


def test_rr_alone_is_a_rural_route():
    a = parse("R.R. #3, Lacombe, AB")
    assert a.removed == ["R.R. #3"] and a.locality == "Lacombe"


def test_dashed_road_number():
    assert parse("52137 Range Road 22-2, Strathcona County, AB").rural.road == 222


def test_six_digit_rural_number_is_flagged():
    a = parse("715070 Rge Rd 50, County of Grande Prairie, AB")
    assert (a.rural.prefix, a.rural.units, a.rural.units_per_mile) == (715, 70, None)
    assert a.warnings


def test_impossible_units_are_flagged():
    assert any("not possible" in w for w in parse("52145 Range Road 222, AB").warnings)


@pytest.mark.parametrize("text,lsd,q,sec,twp,rge,mer", [
    ("NE-16-74-20-W4", None, "NE", 16, 74, 20, 4),
    ("SW 1/4 12-34-5-W4", None, "SW", 12, 34, 5, 4),
    ("LSD 4-12-34-5 W5M, Clearwater County AB", 4, None, 12, 34, 5, 5),
    ("nw 3-50-26 w4m", None, "NW", 3, 50, 26, 4),
])
def test_lld(text, lsd, q, sec, twp, rge, mer):
    d = parse(text).lld
    assert (d.lsd, d.quarter, d.section, d.township, d.range, d.meridian) == (lsd, q, sec, twp, rge, mer)


def test_lld_out_of_range_is_ignored_with_warning():
    a = parse("NE-40-74-20-W4")      # no section 40
    assert a.lld is None and a.warnings


def test_postal_code_rules():
    assert normalize_postal("calgary t2g2l7")[0] == "T2G 2L7"
    assert normalize_postal("D2G 2L7")[0] is None        # D never used
    assert normalize_postal("W2G 2L7")[0] is None        # W never first
    a = parse("123 Main St, Banff, BC T1L 1A1")          # T = Alberta
    assert any("does not match" in w for w in a.warnings)
    assert parse("Box 5, Hanna T0J 1P0").rural_postal_area is True


def test_province_from_postal_when_missing():
    a = parse("123 Main Street, Okotoks T1S 1A1")
    assert a.province == "AB" and a.locality == "Okotoks"


def test_coordinates_outside_canada_are_not_taken():
    assert parse("48.85, 2.35").kind != "coords"


def test_expand_street_only_whole_words():
    assert expand_street("stanley st") == "Stanley Street"
    assert expand_street("st albert trl") == "St Albert Trail"   # leading 'St' is a saint


# ------------------------------------------------------------------ grid loading

def test_corners_survive_edge_jogs():
    # a 2 x 2 square with small jogs on the east and north edges (like road allowances)
    ring = [(0, 0), (-2, 0), (-2, 2), (-1, 2), (-1, 2.01), (0, 2), (0, 1), (0.01, 1), (0, 0)]
    c = corners_of(ring)
    assert c == {"se": (0, 0), "sw": (-2, 0), "nw": (-2, 2), "ne": (0, 2)}


def test_from_geojson(tmp_path):
    feat = {"type": "Feature", "properties": {"M": 4, "RGE": 22, "TWP": 52},
            "geometry": {"type": "Polygon", "coordinates": [[
                [-113.0, 53.4], [-113.15, 53.4], [-113.15, 53.49], [-113.0, 53.49], [-113.0, 53.4]]]}}
    p = tmp_path / "t.geojson"
    p.write_text(json.dumps({"type": "FeatureCollection", "features": [feat]}))
    g = TownshipGrid.from_geojson(p)
    t = g.get(4, 22, 52)
    assert t.se == (-113.0, 53.4) and t.nw == (-113.15, 53.49)
    assert g.meridians_with(22, 52) == [4]


def test_synthetic_grid_sizes():
    g = TownshipGrid.synthetic()
    t = g.get(4, 1, 1)
    assert t.se == (-110.0, 49.0) and len(g) == 2 * 30 * 126
