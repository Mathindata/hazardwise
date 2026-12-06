"""GridFirstGeocoder: grid results mapped to honest confidence; everything else falls back."""
import sys
import types

import pytest

sys.modules.setdefault("geopy", types.ModuleType("geopy"))

from hazardwise.address.resolve import Resolution  # noqa: E402
from hazardwise.geocoding.geocoder import GeocodeResult  # noqa: E402
from hazardwise.geocoding.grid_first import GridFirstGeocoder  # noqa: E402


def res(status, radius=60.0, kind="rural_grid", cleaned="52137 Range Road 222, Strathcona County, AB"):
    return Resolution(input="x", status=status, kind=kind, cleaned=cleaned,
                      lat=53.48 if status in ("located", "ambiguous") else None,
                      lon=-113.15 if status in ("located", "ambiguous") else None,
                      radius_m=radius, reason="closest to municipality 'Strathcona County'",
                      candidates=[{"method": "52137 range road 222, W4"}],
                      changes=["removed mailing details (not a location): RR 2"])


class Fallback:
    def __init__(self, ok_on=None):
        self.calls, self.ok_on = [], ok_on

    def geocode(self, q):
        self.calls.append(q)
        if self.ok_on is None or q == self.ok_on:
            return GeocodeResult(51.0, -114.0, q, "A", 1, "osm")
        raise ValueError("not found")


def test_confident_grid_result_is_street_level():
    g = GridFirstGeocoder(fallback=Fallback(), resolver=lambda a: res("located"))
    r = g.geocode("RR 2, 52137 Rge Rd 222, Strathcona County AB")
    assert (r.latitude, r.longitude, r.confidence) == (53.48, -113.15, "B")
    assert "survey grid" in r.method and "RR 2" in r.method


def test_wide_or_ambiguous_grid_result_is_town_level():
    assert GridFirstGeocoder(resolver=lambda a: res("located", radius=1100)).geocode("x").confidence == "C"
    r = GridFirstGeocoder(resolver=lambda a: res("ambiguous")).geocode("x")
    assert r.confidence == "C" and "several places fit" in r.method


def test_city_address_goes_to_fallback_with_cleaned_text_first():
    fb = Fallback()
    g = GridFirstGeocoder(fallback=fb, resolver=lambda a: res("not_grid", kind="civic",
                                                               cleaned="123 Macleod Trail SW, Calgary, AB"))
    assert g.geocode("5-123 macleod trl sw, calgary").confidence == "A"
    assert fb.calls == ["123 Macleod Trail SW, Calgary, AB"]


def test_fallback_retries_raw_text_then_raises():
    fb = Fallback(ok_on="raw text")
    g = GridFirstGeocoder(fallback=fb, resolver=lambda a: res("not_found", cleaned="cleaned"))
    assert g.geocode("raw text").display_name == "raw text"
    assert fb.calls == ["cleaned", "raw text"]
    with pytest.raises(ValueError):
        GridFirstGeocoder(fallback=Fallback(ok_on="nothing"),
                          resolver=lambda a: res("not_found", cleaned="c")).geocode("r")
