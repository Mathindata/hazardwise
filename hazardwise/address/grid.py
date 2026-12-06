"""The Alberta Township System (ATS) grid: township corners, loaded from the open ATS v4.1 data.

A township is a near-square, about 6 miles (9.7 km) a side, named by (meridian, range, township):
  * meridian 4, 5, 6 in Alberta (the W4, W5, W6 in "NE-16-74-20-W4"),
  * range counts WEST from the meridian (1, 2, 3, ...),
  * township counts NORTH from the 49th parallel (1, 2, ... 126).

Townships are not perfect squares on the Earth: range lines get closer going north (meridians
converge), and every few townships there is a correction line where the grid jogs. So we never
assume a size. We store the four real corners of each township and interpolate inside it.

Get the data with scripts/fetch_ats_grid.py (run it on your machine; it writes a GeoJSON file).
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

LonLat = tuple[float, float]
MILE_M = 1609.344


@dataclass(frozen=True)
class Township:
    meridian: int
    range: int
    township: int
    se: LonLat
    sw: LonLat
    nw: LonLat
    ne: LonLat


def corners_of(ring: list[LonLat]) -> dict[str, LonLat]:
    """Pick the 4 corners of a near-square polygon ring.

    Project the points to a local flat plane in metres (x east, y north) around the ring's
    centre, then the SE corner is the point with the largest (x - y), SW the largest (-x - y),
    NW the largest (-x + y), NE the largest (x + y). Small jogs along the edges (road
    allowances, correction lines) do not change which points are the extremes.
    """
    lon0 = sum(p[0] for p in ring) / len(ring)
    lat0 = sum(p[1] for p in ring) / len(ring)
    k = math.cos(math.radians(lat0))

    def xy(p):
        return ((p[0] - lon0) * k, p[1] - lat0)

    best = {}
    for name, (sx, sy) in {"se": (1, -1), "sw": (-1, -1), "nw": (-1, 1), "ne": (1, 1)}.items():
        best[name] = max(ring, key=lambda p: sx * xy(p)[0] + sy * xy(p)[1])
    return best


class TownshipGrid:
    def __init__(self, townships: list[Township]):
        self._by_key = {(t.meridian, t.range, t.township): t for t in townships}

    def __len__(self) -> int:
        return len(self._by_key)

    def get(self, meridian: int, rng: int, township: int) -> Township | None:
        return self._by_key.get((meridian, rng, township))

    def meridians_with(self, rng: int, township: int) -> list[int]:
        """Meridians where this (range, township) exists. A rural address does not say its
        meridian, so the decoder tries each one and the scoring step picks using the town."""
        return sorted(m for (m, r, t) in self._by_key if r == rng and t == township)

    # -------------------------------------------------------------- loading

    @classmethod
    def from_geojson(cls, path: str | Path) -> "TownshipGrid":
        """Read the file written by scripts/fetch_ats_grid.py (fields M, RGE, TWP)."""
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        towns = []
        for f in data["features"]:
            p, g = f["properties"], f.get("geometry")
            if not g:
                continue
            rings = (g["coordinates"] if g["type"] == "Polygon"
                     else max(g["coordinates"], key=lambda poly: len(poly[0])))
            ring = [tuple(pt[:2]) for pt in rings[0]]
            c = corners_of(ring)
            towns.append(Township(int(p["M"]), int(p["RGE"]), int(p["TWP"]),
                                  c["se"], c["sw"], c["nw"], c["ne"]))
        return cls(towns)

    @classmethod
    def synthetic(cls, meridians=(4, 5), ranges=range(1, 31), townships=range(1, 127),
                  meridian_lon={4: -110.0, 5: -114.0, 6: -118.0}) -> "TownshipGrid":
        """A perfect, flat test grid: every township exactly 6 x 6 miles, no convergence.

        Only for tests. The real grid differs by up to hundreds of metres, which is why the
        decoder must interpolate between real corners instead of using fixed sizes.
        """
        deg_lat = 6 * MILE_M / 111_320.0
        towns = []
        for m in meridians:
            for t in townships:
                lat_s = 49.0 + (t - 1) * deg_lat
                lat_n = lat_s + deg_lat
                k = math.cos(math.radians(49.0))   # fixed width in degrees: flat test grid
                deg_lon = 6 * MILE_M / (111_320.0 * k)
                for r in ranges:
                    lon_e = meridian_lon[m] - (r - 1) * deg_lon
                    lon_w = lon_e - deg_lon
                    towns.append(Township(m, r, t, (lon_e, lat_s), (lon_w, lat_s),
                                          (lon_w, lat_n), (lon_e, lat_n)))
        return cls(towns)


def distance_m(a: LonLat, b: LonLat) -> float:
    """Great-circle distance in metres between two (lon, lat) points."""
    lon1, lat1, lon2, lat2 = map(math.radians, (*a, *b))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 2 * 6_371_008.8 * math.asin(math.sqrt(h))
