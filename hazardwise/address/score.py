"""Stage 5 of the address resolver: choose among candidate points without knowing the truth.

A rural address can decode to several points: one per meridian (W4/W5/W6 share range and
township numbers), and, when the municipality is unknown, one per address scheme. The text
usually still says WHERE: a municipality, a postal code. Each of those is an area we know from
the National Address Register (median building position, and the radius holding 90% of its
buildings: places_ab.csv). The best candidate is the one that sits most comfortably inside
those areas.

Score of a candidate = min over hints of  distance(candidate, hint centre) / hint radius.
Below 1 means "inside the area"; the lower, the better. We call the choice CONFIDENT when the
best candidate is inside an area and the runner-up is clearly worse (or there is no runner-up).
"""
from __future__ import annotations

import csv
import difflib
from dataclasses import dataclass, field
from pathlib import Path

from .decode import GridPoint
from .grid import distance_m
from .parse import ParsedAddress
from .schemes import norm

DEFAULT_PATH = Path(__file__).parent / "data" / "places_ab.csv"
MIN_RADIUS_M = 3000.0      # a small town or one postal code still deserves a few km of slack


@dataclass(frozen=True)
class Hint:
    lon: float
    lat: float
    radius_m: float
    source: str            # e.g. "municipality 'Strathcona County'", "postal area T8B"


@dataclass
class Choice:
    best: GridPoint | None
    score: float | None
    confident: bool
    reason: str
    ranked: list[tuple[GridPoint, float | None]] = field(default_factory=list)


class Places:
    def __init__(self, rows: list[dict]):
        self.csd = {r["key"]: r for r in rows if r["kind"] == "csd"}
        self.csd_norm = {}
        for r in sorted(self.csd.values(), key=lambda r: int(r["n"])):
            self.csd_norm[norm(r["key"])] = r
        self.fsa = {r["key"]: r for r in rows if r["kind"] == "fsa"}
        self.postal = {r["key"]: r for r in rows if r["kind"] == "postal"}

    @classmethod
    def load(cls, path: str | Path = DEFAULT_PATH) -> "Places":
        p = Path(path)
        return cls(list(csv.DictReader(open(p, encoding="utf-8")))) if p.exists() else cls([])

    @staticmethod
    def _hint(r: dict, source: str) -> Hint:
        return Hint(float(r["lon"]), float(r["lat"]), max(float(r["r90_m"]), MIN_RADIUS_M), source)

    def municipality(self, name: str | None) -> dict | None:
        if not name:
            return None
        for k, r in self.csd.items():
            if k.lower() == name.lower():
                return r
        n = norm(name)
        if n in self.csd_norm:
            return self.csd_norm[n]
        close = difflib.get_close_matches(n, list(self.csd_norm), n=1, cutoff=0.85)
        return self.csd_norm[close[0]] if close else None

    def hints(self, a: ParsedAddress) -> list[Hint]:
        """Every area the address names, smallest first."""
        out = []
        if a.postal_code and a.postal_code in self.postal:
            out.append(self._hint(self.postal[a.postal_code], f"postal code {a.postal_code}"))
        if a.postal_code and a.postal_code[:3] in self.fsa:
            out.append(self._hint(self.fsa[a.postal_code[:3]], f"postal area {a.postal_code[:3]}"))
        m = self.municipality(a.locality)
        if m:
            out.append(self._hint(m, f"municipality '{m['key']}'"))
        return sorted(out, key=lambda h: h.radius_m)


def score_point(p: GridPoint, hints: list[Hint]) -> tuple[float, str]:
    best = min(((distance_m((p.lon, p.lat), (h.lon, h.lat)) / h.radius_m, h.source) for h in hints),
               key=lambda x: x[0])
    return best


def choose(cands: list[GridPoint], a: ParsedAddress, places: Places) -> Choice:
    if not cands:
        return Choice(None, None, False, "no candidate")
    hints = places.hints(a)
    if not hints:
        if len(cands) == 1:
            return Choice(cands[0], None, True, "only one candidate", [(cands[0], None)])
        return Choice(cands[0], None, False,
                      f"{len(cands)} candidates and no municipality or postal code to choose by",
                      [(c, None) for c in cands])
    scored = sorted(((c, *score_point(c, hints)) for c in cands), key=lambda x: x[1])
    best, s1, src = scored[0]
    s2 = scored[1][1] if len(scored) > 1 else None
    confident = s1 <= 1.5 and (s2 is None or s2 >= 3 * max(s1, 0.2))
    why = (f"closest to {src} ({s1:.2f} of its radius)" +
           ("" if s2 is None else f"; next candidate at {s2:.2f}"))
    return Choice(best, s1, confident, why, [(c, s) for c, s, _ in scored])
