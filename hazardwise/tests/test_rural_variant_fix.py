"""Regression test: a stage-2 rural variant hit must be returned, not swallowed."""
import sys, types
sys.modules.setdefault("geopy", types.ModuleType("geopy"))

from hazardwise.geocoding import rural
from hazardwise.geocoding.geocoder import GeocodeResult


class OnlyCleanVariants:
    def geocode(self, a):
        if "Range Road" in a:
            return GeocodeResult(53.5, -113.1, a, "B", 1, "osm")
        raise ValueError("not found")


def test_stage2_variant_is_returned(monkeypatch):
    monkeypatch.setattr(rural, "_photon", lambda q: None)
    r = rural.RuralAwareGeocoder(base=OnlyCleanVariants()).geocode(
        "52137 Rge Rd 222, Strathcona County, AB")
    assert (r.latitude, r.longitude) == (53.5, -113.1)
    assert "rural variant" in r.method
