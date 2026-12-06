"""Stage 2 of the address resolver: turn survey-grid addresses into coordinates by calculation.

No search engine is involved. A legal land description or a prairie rural address names a
position on the ATS grid; we find the township's four real corners (grid.py) and interpolate.

YOUR PART (Matin). Three functions, in this order; each has spec tests in
hazardwise/tests/test_address_decode_spec.py that turn on when you replace the stub.

Coordinates inside one township: (u, v), both from 0 to 1.
    u = fraction of the way from the EAST edge toward the WEST edge   (ranges count westward)
    v = fraction of the way from the SOUTH edge toward the NORTH edge (townships count northward)

        NW (u=1,v=1) ---------------- NE (u=0,v=1)
           |                               |
           |            township           |
           |                               |
        SW (u=1,v=0) ---------------- SE (u=0,v=0)

A township is 6 miles a side, so one mile is 1/6 in u or v.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .grid import MILE_M, LonLat, Township, TownshipGrid
from .parse import LLD, RuralGrid


@dataclass
class GridPoint:
    lon: float
    lat: float
    meridian: int
    range: int
    township: int
    radius_m: float       # how far the true spot can be from (lon, lat), in metres
    method: str           # one plain sentence for the report, e.g. "NE-16-74-20-W4: quarter centre"


# ------------------------------------------------------------------ YOUR PART, step 1


def bilinear(t: Township, u: float, v: float) -> LonLat:
    """The point at (u, v) inside township t, as (lon, lat).

    Bilinear interpolation between the four corners: the weight of each corner is the product
    of how close (u, v) is to it in each direction. Check: (0, 0) must give t.se exactly,
    (1, 1) t.nw, and (0.5, 0.5) the average of the four corners.

    Why not just "lon = east + u * width"? Because the real township is a slightly skewed
    quadrilateral (range lines converge going north), so its width depends on v.
    Bilinear interpolation follows the real edges.
    """
    raise NotImplementedError("bilinear: step 1")


# ------------------------------------------------------------------ YOUR PART, step 2


def lld_point(lld: LLD, grid: TownshipGrid) -> GridPoint | None:
    """Centre of the parcel a legal land description names. None if the township is not in the grid.

    Sections 1..36 are numbered back and forth (boustrophedon), starting at the SE corner:

        31 32 33 34 35 36      row 5 (north)    -> runs west to east
        30 29 28 27 26 25      row 4            -> east to west
        19 20 21 22 23 24      row 3
        18 17 16 15 14 13      row 2
         7  8  9 10 11 12      row 1
         6  5  4  3  2  1      row 0 (south)    -> section 1 is in the SE corner

    (Read the picture with WEST on the left.) Each section is 1 mile = 1/6 of the township.

    Inside a section:
      * quarter NE / NW / SE / SW is that quarter (half a mile square); use its centre.
      * LSD 1..16 is a 4 x 4 grid numbered the same back-and-forth way, LSD 1 in the SE corner,
        1-4 going west along the south row, 5-8 going east, 9-12 west, 13-16 east.
      * neither: the section's centre.

    radius_m = half the diagonal of the parcel: section MILE_M*sqrt(2)/2, quarter half that,
    LSD a quarter of that.
    """
    raise NotImplementedError("lld_point: step 2")


# ------------------------------------------------------------------ YOUR PART, step 3


def rural_points(r: RuralGrid, grid: TownshipGrid) -> list[GridPoint]:
    """Points for a prairie rural address, one per meridian where the township exists.

    The address does not say its meridian, so return a candidate for each one in
    grid.meridians_with(range, township). The scoring step later picks the one near the town.

    Road numbers: the last digit is the mile inside the range or township.
        Range Road 222    -> range 22, 2 miles west of the range's EAST edge     -> u = 2/6
        Township Road 521 -> township 52, 1 mile north of its SOUTH edge          -> v = 1/6

    The address number holds the cross road and the position past it (r.prefix, r.units):
        On a RANGE road "52137 Range Road 222":
            prefix 521 = Township Road 521 (township 52, mile 1), units 37 of 40 north of it
            -> township 52, range 22,  u = 2/6,  v = (1 + 37/40) / 6
        On a TOWNSHIP road "22137 Township Road 521":
            prefix 221 = Range Road 221 (range 22, mile 1), units 37 of 40 west of it
            -> township 52, range 22,  u = (1 + 37/40) / 6,  v = 1/6

    Rules:
      * the mile digit of a road or prefix must be 0..5; otherwise return [] (not a valid grid road)
      * r.units_per_mile is None (county spacing unknown): put the point in the middle of that
        mile (offset 0.5 mile) and use radius MILE_M / 2
      * otherwise radius_m = MILE_M / r.units_per_mile (one address unit)
      * road_kind "highway": return [] for now (a highway can run either way)
    """
    raise NotImplementedError("rural_points: step 3")
