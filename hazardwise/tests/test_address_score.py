"""Tests for the scoring step (choosing among candidate points)."""
import pytest

from hazardwise.address.decode import GridPoint
from hazardwise.address.parse import parse
from hazardwise.address.score import Places, choose

ROWS = [
    {"kind": "csd", "key": "Strathcona County", "lat": "53.55", "lon": "-113.10", "n": "9000", "r90_m": "25000"},
    {"kind": "csd", "key": "Clearwater County", "lat": "52.20", "lon": "-115.10", "n": "4000", "r90_m": "60000"},
    {"kind": "fsa", "key": "T8B", "lat": "53.50", "lon": "-113.15", "n": "3000", "r90_m": "20000"},
    {"kind": "postal", "key": "T8B 1A1", "lat": "53.48", "lon": "-113.15", "n": "40", "r90_m": "800"},
]
W4 = GridPoint(-113.148, 53.482, 4, 22, 52, 33.0, "W4")    # east of Edmonton
W5 = GridPoint(-117.150, 53.482, 5, 22, 52, 33.0, "W5")    # ~265 km west


@pytest.fixture
def places():
    return Places(ROWS)


def test_municipality_picks_the_right_meridian(places):
    a = parse("52137 Range Road 222, Strathcona County, AB")
    c = choose([W5, W4], a, places)
    assert c.best is W4 and c.confident and "Strathcona" in c.reason


def test_spelling_and_form_are_forgiven(places):
    assert choose([W5, W4], parse("52137 Range Road 222, strathcnoa county, ab"), places).best is W4
    assert choose([W5, W4], parse("52137 Range Road 222, County of Strathcona"), places).best is W4


def test_postal_code_alone_is_enough(places):
    c = choose([W5, W4], parse("52137 Range Road 222, AB T8B 1A1"), places)
    assert c.best is W4 and c.confident and "postal" in c.reason


def test_no_hint_with_two_candidates_is_not_confident(places):
    c = choose([W5, W4], parse("52137 Range Road 222, AB"), places)
    assert not c.confident and len(c.ranked) == 2


def test_single_candidate_without_hint_is_confident(places):
    assert choose([W4], parse("52137 Range Road 222, AB"), places).confident


def test_candidate_far_outside_named_area_is_not_confident(places):
    c = choose([W5], parse("52137 Range Road 222, Strathcona County, AB"), places)
    assert c.best is W5 and not c.confident        # the only candidate contradicts the county


def test_empty_places_table_still_works():
    c = choose([W4, W5], parse("52137 Range Road 222, Strathcona County, AB"), Places([]))
    assert c.best is W4 and not c.confident
