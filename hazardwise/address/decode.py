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
    se_weight = (1 - u) * (1 - v)
    sw_weight = u * (1 - v)
    ne_weight = (1 - u) * v
    nw_weight = u * v
    lon, lat = (
        se * se_weight + sw * sw_weight + ne * ne_weight + nw * nw_weight
        for se, sw, ne, nw in zip(t.se, t.sw, t.ne, t.nw)
    )
    return lon, lat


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
    township = grid.get(lld.meridian, lld.range, lld.township)
    if township is None:
        return None

    row, col = divmod(lld.section - 1, 6)
    if row % 2:
        col = 5 - col

    description = f"{lld.section}-{lld.township}-{lld.range}-W{lld.meridian}"
    if lld.lsd is not None:
        lsd_row, lsd_col = divmod(lld.lsd - 1, 4)
        if lsd_row % 2:
            lsd_col = 3 - lsd_col
        east_offset = (lsd_col + 0.5) / 4
        south_offset = (lsd_row + 0.5) / 4
        parcel_width = 0.25
        method = f"{lld.lsd}-{description}: LSD centre"
    elif lld.quarter is not None:
        east_offset = 0.75 if lld.quarter.endswith("W") else 0.25
        south_offset = 0.75 if lld.quarter.startswith("N") else 0.25
        parcel_width = 0.5
        method = f"{lld.quarter}-{description}: quarter centre"
    else:
        east_offset = south_offset = 0.5
        parcel_width = 1.0
        method = f"{description}: section centre"

    lon, lat = bilinear(township, (col + east_offset) / 6, (row + south_offset) / 6)
    radius_m = MILE_M * parcel_width * math.sqrt(2) / 2
    return GridPoint(lon, lat, lld.meridian, lld.range, lld.township, radius_m, method)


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
    if r.road_kind not in ("range", "township"):
        return []

    road_grid_number, road_mile = divmod(r.road, 10)
    cross_grid_number, cross_mile = divmod(r.prefix, 10)
    if road_mile > 5 or cross_mile > 5:
        return []

    if r.units_per_mile is None:
        offset = 0.5
        radius_m = MILE_M / 2
        method = "midpoint of the mile (spacing unknown)"
    else:
        # numbering starts offset_m metres past the cross road (fitted per municipality)
        offset = r.offset_m / MILE_M + r.units / r.units_per_mile
        radius_m = MILE_M / r.units_per_mile
        method = "calculated from address units"

    if r.road_kind == "range":
        range_number, township_number = road_grid_number, cross_grid_number
        u, v = road_mile / 6, (cross_mile + offset) / 6
    else:
        range_number, township_number = cross_grid_number, road_grid_number
        u, v = (cross_mile + offset) / 6, road_mile / 6

    points = []
    for meridian in grid.meridians_with(range_number, township_number):
        township = grid.get(meridian, range_number, township_number)
        if township is not None:
            lon, lat = bilinear(township, u, v)
            points.append(GridPoint(
                lon, lat, meridian, range_number, township_number, radius_m,
                f"{r.number} {r.road_kind} road {r.road}, W{meridian}: {method}"
            ))
    return points
