"""Tests for hazardwise/address/schemes.py (plumbing)."""
import csv

import pytest

from hazardwise.address.parse import parse
from hazardwise.address.schemes import SchemeTable, norm

ROWS = [
    # csd, digits, upm, offset, resid, share<100, coverage, n
    ("Strathcona County", 2, 82.2, 20.3, 25.7, 0.931, 0.982, 2757),
    ("Wetaskiwin County No. 10", 3, 85.7, 37.2, 35.0, 0.887, 0.941, 2494),
    ("Parkland County", 2, 33.0, 2.2, 38.9, 0.872, 0.896, 3176),
    ("Rocky View County", 3, 270.6, 55.8, 39.3, 0.812, 0.853, 3386),
    ("Kneehill County", 3, 139.5, 344.5, 152.7, 0.36, 0.976, 1022),
    ("Lac Ste. Anne County", 2, 34.9, 56.5, 88.8, 0.544, 0.806, 1469),
]


@pytest.fixture
def table(tmp_path):
    p = tmp_path / "s.csv"
    with open(p, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["csd", "unit_digits", "units_per_mile", "offset_m", "median_resid_m",
                    "share_resid_lt_100m", "coverage", "n_fit"])
        w.writerows(ROWS)
        w.writerow(["Foothills County", "", "", "", "", "", "", ""])     # no fit
    return SchemeTable.load(p)


def test_norm_forms():
    assert norm("Wetaskiwin County No. 10") == norm("County of Wetaskiwin") == "wetaskiwin"
    assert norm("Lac Ste. Anne County") == norm("Lac Saint Anne") == "lac st anne"


@pytest.mark.parametrize("name,csd,how", [
    ("Strathcona County", "Strathcona County", "exact"),
    ("STRATHCONA COUNTY", "Strathcona County", "exact"),
    ("County of Wetaskiwin", "Wetaskiwin County No. 10", "same name"),
    ("strathcnoa county", "Strathcona County", "spelling"),
    ("Lac St. Anne County", "Lac Ste. Anne County", "same name"),
])
def test_lookup(table, name, csd, how):
    s, why = table.lookup(name)
    assert s.csd == csd and how in why


def test_unknown_and_no_fit(table):
    assert table.lookup("Atlantis")[0] is None
    assert table.lookup("Foothills County")[0] is None      # row without a fit is not loaded
    assert table.lookup(None)[0] is None


def test_reliability_and_radius(table):
    assert table.lookup("Strathcona County")[0].reliable
    k = table.lookup("Kneehill County")[0]
    assert not k.reliable and k.radius_m == pytest.approx(5 * 152.7)
    assert table.lookup("Strathcona County")[0].radius_m == pytest.approx(2.5 * 25.7)


def test_apply_resplits_the_number(table):
    a = parse("93076 Range Road 254, County of Wetaskiwin, AB")   # 3 unit digits there
    [(r, s)] = table.apply(a.rural, a.locality)
    assert (r.prefix, r.units, r.units_per_mile, r.offset_m) == (93, 76, 85.7, 37.2)
    assert "Wetaskiwin" in r.scheme and s.unit_digits == 3


def test_unknown_county_tries_each_reliable_family(table):
    a = parse("52137 Range Road 222, AB")
    pairs = table.apply(a.rural, a.locality)
    fams = sorted((s.unit_digits, round(s.units_per_mile)) for _, s in pairs)
    assert fams == [(2, 33), (2, 82), (3, 86), (3, 271)]           # weak fits are not used
    assert all("unknown" in r.scheme for r, _ in pairs)


def test_empty_table_changes_nothing():
    a = parse("52137 Range Road 222, Strathcona County, AB")
    [(r, s)] = SchemeTable([]).apply(a.rural, a.locality)
    assert r == a.rural and s is None


def test_typo_matching():
    from hazardwise.address.schemes import match_key, osa_distance
    assert osa_distance("tabre", "taber") == 1 and osa_distance("abc", "abc") == 0
    keys = ["taber", "strathcona", "wetaskiwin", "beaver", "bever lake"]
    assert match_key("tabre", keys) == "taber"
    assert match_key("strathcnoa", keys) == "strathcona"
    assert match_key("wetaksiwni", keys) == "wetaskiwin"        # 2 swaps, long name
    assert match_key("xyz", keys) is None
    assert match_key("bevr", ["beaver", "bever"]) == "bever"     # 1 edit beats 2
    assert match_key("bea", ["bear", "beat"]) is None            # tie: refuse to guess


def test_typo_in_the_word_county(table):
    from hazardwise.address.schemes import norm
    assert norm("red deer coutny") == "red deer" and norm("Strathcona Cuonty") == "strathcona"
    assert norm("Countess") == "countess"
    assert norm("Rural Two Hills County") == norm("Two Hills County No. 21") == "two hills"                       # 2 edits from county: a real word
    assert table.lookup("strathcona coutny")[0].csd == "Strathcona County"
