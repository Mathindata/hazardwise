"""One call for the whole address resolver: text in, location (or a question) out.

    from hazardwise.address.resolve import resolve
    r = resolve("RR 2 Box 5, 52137 Rge Rd 222, Strathcona County AB")
    r.status      -> "located" | "ambiguous" | "not_grid" | "not_found"
    r.lat, r.lon, r.radius_m, r.confident, r.reason, r.candidates, r.changes, r.warnings

"located"   one clear point (or one confident pick among several)
"ambiguous" several candidates and nothing in the text to choose by: ask the user which
            municipality (the chatbot does exactly that)
"not_grid"  a city street address etc.: send r.cleaned to the text geocoder instead
"not_found" a grid address that decodes to nothing (bad mile digit, township not in grid)

Needs data/ats/townships.geojson (scripts/fetch_ats_grid.py) and the two tables in
hazardwise/address/data/ (scripts/calibrate_rural_schemes.py). Loaded once, on first use.
"""
from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path

from .decode import lld_point, rural_points
from .grid import TownshipGrid
from .parse import parse
from .schemes import SchemeTable
from .score import Places, choose

ROOT = Path(__file__).resolve().parents[2]


@dataclass
class Resolution:
    input: str
    status: str
    kind: str
    cleaned: str
    lat: float | None = None
    lon: float | None = None
    radius_m: float | None = None
    confident: bool = False
    reason: str = ""
    candidates: list[dict] = field(default_factory=list)   # best first, up to 4
    changes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@lru_cache(maxsize=1)
def _data(grid_path: str | None = None):
    gp = Path(grid_path or os.getenv("HW_ATS_GRID", ROOT / "data" / "ats" / "townships.geojson"))
    grid = TownshipGrid.from_geojson(gp) if gp.exists() else TownshipGrid([])
    return grid, SchemeTable.load(), Places.load()


def resolve(text: str, *, grid: TownshipGrid | None = None, table: SchemeTable | None = None,
            places: Places | None = None) -> Resolution:
    if grid is None or table is None or places is None:
        g0, t0, p0 = _data()
        grid, table, places = grid or g0, table or t0, places or p0
    a = parse(text)
    res = Resolution(input=text, status="not_grid", kind=a.kind, cleaned=a.cleaned,
                     changes=list(a.changes), warnings=list(a.warnings))
    if a.kind == "coords":
        res.status, (res.lat, res.lon), res.radius_m, res.confident = "located", a.coords, 10.0, True
        res.reason = "coordinates given"
        return res
    if not (a.lld or a.rural):
        res.reason = "not a survey-grid address; use a text geocoder on the cleaned text"
        return res
    if len(grid) == 0:
        res.status, res.reason = "not_found", "ATS grid not loaded (run scripts/fetch_ats_grid.py)"
        return res

    cands = []
    if a.lld:
        p = lld_point(a.lld, grid)
        cands = [p] if p else []
    else:
        for rr, sc in table.apply(a.rural, a.locality):
            for p in rural_points(rr, grid):
                if sc:
                    p.radius_m = max(p.radius_m, sc.radius_m)
                p.method = f"{p.method} | {rr.scheme}"
                cands.append(p)
    if not cands:
        res.status, res.reason = "not_found", "the grid numbers do not point to an existing township"
        return res

    ch = choose(cands, a, places)
    res.candidates = [{"lat": round(c.lat, 6), "lon": round(c.lon, 6), "radius_m": round(c.radius_m),
                       "meridian": c.meridian, "range": c.range, "township": c.township,
                       "score": None if s is None else round(s, 2), "method": c.method}
                      for c, s in ch.ranked[:4]]
    b = ch.best
    res.lat, res.lon, res.radius_m = round(b.lat, 6), round(b.lon, 6), round(b.radius_m)
    res.confident, res.reason = ch.confident, ch.reason
    res.status = "located" if ch.confident else "ambiguous"
    return res
