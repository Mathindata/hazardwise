"""Per-municipality rural address schemes, fitted from the National Address Register.

scripts/calibrate_rural_schemes.py writes hazardwise/address/data/rural_schemes_ab.csv. This
module reads it, finds the municipality an address names (forgiving spelling and the many ways
counties are written), and re-reads the rural number with that municipality's scheme.

    table = SchemeTable.load()
    for rural, scheme in table.apply(parsed.rural, parsed.locality):  # 1 pair if the county is
        points += rural_points(rural, grid)                            # known, else one per
                                                                       # common scheme
"""
from __future__ import annotations

import csv
import difflib
import re
from dataclasses import dataclass, replace
from pathlib import Path

from .grid import MILE_M
from .parse import RuralGrid

DEFAULT_PATH = Path(__file__).parent / "data" / "rural_schemes_ab.csv"
_DROP = {"county", "rural", "of", "the", "no", "md", "municipal", "district", "municipality",
         "specialized", "sm", "id", "improvement", "special", "area"}


def _generic(w: str) -> bool:
    """A word to ignore when comparing names: 'county', 'no', ... also when mistyped
    ('coutny'), for the longer ones, where a one-letter slip cannot make another real word."""
    if w in _DROP:
        return True
    return len(w) >= 5 and any(len(d) >= 5 and osa_distance(w, d) <= 1 for d in _DROP)


def norm(name: str) -> str:
    """'Wetaskiwin County No. 10', 'County of Wetaskiwin', 'wetaskiwin coutny' -> 'wetaskiwin'."""
    words = re.sub(r"[^a-z ]", " ", name.lower()).split()
    words = ["st" if w in ("st", "ste", "saint", "sainte") else w for w in words]
    return " ".join(w for w in words if not _generic(w))


def osa_distance(a: str, b: str) -> int:
    """Edit distance where insert, delete, replace AND swapping two neighbouring letters each
    cost 1 (optimal string alignment). 'tabre' -> 'taber' is 1, not 2."""
    d = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(len(a) + 1):
        d[i][0] = i
    for j in range(len(b) + 1):
        d[0][j] = j
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            cost = a[i - 1] != b[j - 1]
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[-1][-1]


def match_key(n: str, keys: list[str]) -> str | None:
    """The one key within typo distance of n (1 edit for short names, 2 from 9 letters on).
    None if no key, or more than one key, is that close: better no match than a wrong one."""
    if not n:
        return None
    limit = 1 if len(n) < 9 else 2
    near = [(osa_distance(n, k), k) for k in keys if abs(len(k) - len(n)) <= limit]
    near = sorted(x for x in near if x[0] <= limit)
    if near and (len(near) == 1 or near[0][0] < near[1][0]):
        return near[0][1]
    close = difflib.get_close_matches(n, keys, n=2, cutoff=0.88)
    return close[0] if len(close) == 1 else None


@dataclass(frozen=True)
class Scheme:
    csd: str
    unit_digits: int
    units_per_mile: float
    offset_m: float
    median_resid_m: float
    share_lt_100m: float
    coverage: float
    n_fit: int

    @property
    def reliable(self) -> bool:
        """A clean fit: most houses land on their road, small leftover error, offset near 0."""
        return (self.share_lt_100m >= 0.75 and self.coverage >= 0.7 and self.median_resid_m <= 60
                and abs(self.offset_m) <= 100 and self.n_fit >= 30)

    @property
    def radius_m(self) -> float:
        """How far a decoded point may be from the true spot along the road: about twice the
        median leftover error of the fit (wider for weak fits), never below one unit."""
        k = 2.5 if self.reliable else 5.0
        return max(MILE_M / self.units_per_mile, k * self.median_resid_m)

    def label(self) -> str:
        q = "" if self.reliable else ", weak fit"
        return (f"{self.csd} scheme: {self.unit_digits} unit digits, {self.units_per_mile:.0f} per "
                f"mile, offset {self.offset_m:.0f} m{q}")


class SchemeTable:
    def __init__(self, schemes: list[Scheme]):
        self.schemes = schemes
        self.by_exact = {s.csd.lower(): s for s in schemes}
        self.by_norm: dict[str, Scheme] = {}
        for s in sorted(schemes, key=lambda s: s.n_fit):     # bigger fit wins a name clash
            self.by_norm[norm(s.csd)] = s

    @classmethod
    def load(cls, path: str | Path = DEFAULT_PATH) -> "SchemeTable":
        out = []
        p = Path(path)
        if not p.exists():
            return cls([])
        for r in csv.DictReader(open(p, encoding="utf-8")):
            if not r.get("unit_digits"):
                continue
            out.append(Scheme(r["csd"], int(r["unit_digits"]), float(r["units_per_mile"]),
                              float(r["offset_m"]), float(r["median_resid_m"]),
                              float(r["share_resid_lt_100m"]), float(r["coverage"]), int(r["n_fit"])))
        return cls(out)

    def lookup(self, locality: str | None) -> tuple[Scheme | None, str]:
        """The scheme for a town/county name, and how it was matched (for the report)."""
        if not locality:
            return None, "no municipality given"
        if locality.lower() in self.by_exact:
            return self.by_exact[locality.lower()], "exact name"
        n = norm(locality)
        if n in self.by_norm:
            return self.by_norm[n], "same name, different form"
        k = match_key(n, list(self.by_norm))
        if k:
            return self.by_norm[k], f"spelling corrected to '{self.by_norm[k].csd}'"
        return None, f"'{locality}' not in the scheme table"

    def common(self) -> list[Scheme]:
        """One representative scheme per family (digits, spacing rounded), biggest first.
        Used when the address names no known municipality."""
        fam: dict[tuple, Scheme] = {}
        for s in sorted(self.schemes, key=lambda s: -s.n_fit):
            if s.reliable:
                fam.setdefault((s.unit_digits, round(s.units_per_mile / 10)), s)
        return list(fam.values())

    def apply(self, r: RuralGrid, locality: str | None) -> list[tuple[RuralGrid, Scheme | None]]:
        """Re-read the rural number with the municipality's scheme (or each common scheme).
        Returns (re-read address, scheme used) pairs; [(r, None)] if no scheme fits."""
        s, how = self.lookup(locality)
        chosen = [s] if s else self.common()
        out = []
        for sc in chosen:
            if len(r.number) <= sc.unit_digits:
                continue
            note = sc.label() + ("" if s else " (municipality unknown: one of several tried)")
            if s and how != "exact name":
                note += f"; matched by {how}"
            out.append((replace(r, prefix=int(r.number[:-sc.unit_digits]),
                                units=int(r.number[-sc.unit_digits:]),
                                units_per_mile=sc.units_per_mile, offset_m=sc.offset_m,
                                scheme=note), sc))
        return out or [(r, None)]
