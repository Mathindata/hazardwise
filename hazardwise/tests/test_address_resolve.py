"""The one-call resolver on a synthetic grid with a small scheme and places table."""
from hazardwise.address.grid import TownshipGrid
from hazardwise.address.resolve import resolve
from hazardwise.address.schemes import Scheme, SchemeTable
from hazardwise.address.score import Places

GRID = TownshipGrid.synthetic()          # meridians 4 (-110) and 5 (-114)
TABLE = SchemeTable([Scheme("Strathcona County", 2, 82.2, 20.4, 25.8, 0.93, 0.98, 2719)])
t = GRID.get(4, 22, 52)
PLACES = Places([{"kind": "csd", "key": "Strathcona County", "lat": str((t.se[1] + t.ne[1]) / 2),
                  "lon": str((t.se[0] + t.sw[0]) / 2), "n": "9000", "r90_m": "25000"}])


def r(text):
    return resolve(text, grid=GRID, table=TABLE, places=PLACES)


def test_rural_address_with_county_is_located():
    x = r("RR 2 Box 5, 52137 Rge Rd 222, Strathcona County AB")
    assert x.status == "located" and x.confident
    assert x.candidates[0]["meridian"] == 4 and len(x.candidates) == 2
    assert "Strathcona County scheme" in x.candidates[0]["method"]
    assert any("mailing" in c for c in x.changes)


def test_rural_address_without_county_is_ambiguous():
    x = r("52137 Range Road 222")
    assert x.status == "ambiguous" and not x.confident and len(x.candidates) >= 2


def test_city_address_goes_to_text_geocoder():
    x = r("5-123 macleod trl sw, calgary ab t2g 2l7")
    assert x.status == "not_grid" and x.cleaned == "123 Macleod Trail SW, Calgary, AB"


def test_lld_and_coords():
    assert r("NE-16-74-20-W4").status == "located"
    c = r("53.5461, -113.4938")
    assert c.status == "located" and (c.lat, c.lon) == (53.5461, -113.4938)


def test_bad_grid_numbers():
    assert r("52737 Range Road 222, Strathcona County").status == "not_found"


def test_result_is_plain_data():
    import json
    json.dumps(r("52137 Range Road 222, Strathcona County").to_dict())
