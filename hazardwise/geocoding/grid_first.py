"""Geocoder that tries the survey-grid resolver first, then the text geocoders.

    Rural grid addresses and legal land descriptions -> hazardwise.address.resolve (calculated
    from the ATS grid and the fitted municipality schemes; no web service).
    Everything else -> the existing RuralAwareGeocoder (Nominatim + Photon), fed the CLEANED
    text first (mailing parts such as "RR 2 Site 5 Box 12" removed), then the raw text.

Confidence letters follow the pipeline's meaning, honestly:
    A  rooftop / parcel: never from the grid (it locates the driveway on the road, not the house)
    B  street level: a confident grid result with radius <= 600 m
    C  town level: an ambiguous grid result (several municipalities fit) or a wider radius;
       the report then shows its "location imprecise" warning
"""
from __future__ import annotations

from .geocoder import GeocodeResult

B_MAX_RADIUS_M = 600.0


class GridFirstGeocoder:
    def __init__(self, fallback=None, resolver=None):
        self._fallback = fallback
        self._resolver = resolver

    @property
    def fallback(self):
        if self._fallback is None:
            from .geocoder import NominatimGeocoder
            from .rural import RuralAwareGeocoder
            self._fallback = RuralAwareGeocoder(base=NominatimGeocoder())
        return self._fallback

    def _resolve(self, address: str):
        if self._resolver is not None:
            return self._resolver(address)
        try:
            from ..address.resolve import resolve
        except Exception:          # resolver unavailable: behave like the old geocoder
            return None
        return resolve(address)

    def geocode(self, address: str) -> GeocodeResult:
        r = self._resolve(address)
        if r is not None and r.status in ("located", "ambiguous") and r.lat is not None:
            located = r.status == "located"
            conf = "B" if located and (r.radius_m or 1e9) <= B_MAX_RADIUS_M else "C"
            top = r.candidates[0]["method"] if r.candidates else r.reason
            note = (f"survey grid ({r.kind}): {top}; {r.reason}; about {r.radius_m:.0f} m"
                    if r.radius_m is not None else f"survey grid ({r.kind}): {top}; {r.reason}")
            if not located:
                note += ("; several places fit this address, so the municipality or postal code "
                         "is needed to be sure")
            if r.changes:
                note += "; address cleaned: " + "; ".join(r.changes)
            return GeocodeResult(r.lat, r.lon, r.cleaned or address, conf, 0, note)

        queries = []
        if r is not None and r.cleaned:
            queries.append(r.cleaned)
        queries.append(address)
        last = None
        for q in dict.fromkeys(queries):          # keep order, drop duplicates
            try:
                return self.fallback.geocode(q)
            except Exception as exc:
                last = exc
        raise last if last else ValueError(f"could not geocode {address!r}")
