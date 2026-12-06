"""SPEC for hazardwise/address/decode.py (Matin's part). Skipped until each function is written.

    pytest hazardwise/tests/test_address_decode_spec.py -v

The grid here is synthetic: every township a perfect 6 x 6 mile rectangle, so the expected
answers can be worked out by hand. With a rectangle, bilinear interpolation reduces to
    lon = lon_east + u * (lon_west - lon_east),   lat = lat_south + v * (lat_north - lat_south)
"""
import inspect
import math

import pytest

from hazardwise.address import decode
from hazardwise.address.decode import bilinear, lld_point, rural_points
from hazardwise.address.grid import MILE_M, Township, TownshipGrid, distance_m
from hazardwise.address.parse import LLD, RuralGrid, parse


def written(*fns):
    missing = [f.__name__ for f in fns if "raise NotImplementedError(" in inspect.getsource(f)]
    return pytest.mark.skipif(bool(missing), reason=f"not written yet: {', '.join(missing)}")


GRID = TownshipGrid.synthetic()


def expect(mer, rge, twp, u, v):
    t = GRID.get(mer, rge, twp)
    return (t.se[0] + u * (t.sw[0] - t.se[0]), t.se[1] + v * (t.ne[1] - t.se[1]))


def close(p, q, tol_m=1.0):
    return distance_m(p, q) <= tol_m


# ------------------------------------------------------------------ step 1: bilinear

SKEW = Township(4, 1, 1, se=(0.0, 0.0), sw=(-10.0, 0.0), nw=(-8.0, 10.0), ne=(2.0, 10.0))


@written(bilinear)
@pytest.mark.parametrize("u,v,want", [
    (0, 0, (0.0, 0.0)), (1, 0, (-10.0, 0.0)), (1, 1, (-8.0, 10.0)), (0, 1, (2.0, 10.0)),
    (0.5, 0.5, (-4.0, 5.0)),          # average of the 4 corners
    (0.5, 0.0, (-5.0, 0.0)),          # middle of the south edge
    (0.5, 1.0, (-3.0, 10.0)),         # middle of the north edge (shifted east: skewed shape)
])
def test_bilinear_on_a_skewed_township(u, v, want):
    got = bilinear(SKEW, u, v)
    assert got == pytest.approx(want)


# ------------------------------------------------------------------ step 2: legal land descriptions

@written(bilinear, lld_point)
@pytest.mark.parametrize("sec,u,v", [
    (1, 0.5 / 6, 0.5 / 6),            # SE corner section
    (6, 5.5 / 6, 0.5 / 6),            # SW corner
    (7, 5.5 / 6, 1.5 / 6),            # row 1 starts at the WEST
    (12, 0.5 / 6, 1.5 / 6),
    (16, 3.5 / 6, 2.5 / 6),           # row 2 runs east to west: 13 at east ... 16 is 4th
    (36, 0.5 / 6, 5.5 / 6),           # NE corner
    (31, 5.5 / 6, 5.5 / 6),           # NW corner
])
def test_section_centres(sec, u, v):
    p = lld_point(LLD(section=sec, township=74, range=20, meridian=4), GRID)
    assert close((p.lon, p.lat), expect(4, 20, 74, u, v))
    assert (p.meridian, p.range, p.township) == (4, 20, 74)
    assert p.radius_m == pytest.approx(MILE_M * math.sqrt(2) / 2)


@written(bilinear, lld_point)
@pytest.mark.parametrize("q,du,dv", [("SE", 0.25, 0.25), ("SW", 0.75, 0.25),
                                     ("NE", 0.25, 0.75), ("NW", 0.75, 0.75)])
def test_quarter_sections(q, du, dv):
    # section 16 sits at column 3 from the east, row 2
    p = lld_point(LLD(section=16, township=74, range=20, meridian=4, quarter=q), GRID)
    assert close((p.lon, p.lat), expect(4, 20, 74, (3 + du) / 6, (2 + dv) / 6))
    assert p.radius_m == pytest.approx(MILE_M * math.sqrt(2) / 4)


@written(bilinear, lld_point)
@pytest.mark.parametrize("lsd,col,row", [(1, 0, 0), (4, 3, 0), (5, 3, 1), (8, 0, 1),
                                         (9, 0, 2), (12, 3, 2), (13, 3, 3), (16, 0, 3)])
def test_lsd(lsd, col, row):
    # section 1: column 0, row 0 of the township
    p = lld_point(LLD(section=1, township=34, range=5, meridian=5, lsd=lsd), GRID)
    assert close((p.lon, p.lat), expect(5, 5, 34, (col + 0.5) / 4 / 6, (row + 0.5) / 4 / 6))
    assert p.radius_m == pytest.approx(MILE_M * math.sqrt(2) / 8)


@written(bilinear, lld_point)
def test_lld_from_parsed_text_and_missing_township():
    a = parse("NE-16-74-20-W4")
    assert lld_point(a.lld, GRID) is not None
    assert lld_point(LLD(section=1, township=1, range=1, meridian=6), GRID) is None  # no W6 here


# ------------------------------------------------------------------ step 3: rural grid addresses

@written(bilinear, rural_points)
def test_range_road_address():
    r = parse("52137 Range Road 222, Strathcona County, AB").rural
    pts = {p.meridian: p for p in rural_points(r, GRID)}
    assert set(pts) == {4, 5}                       # meridian unknown: one candidate each
    p = pts[4]
    assert (p.range, p.township) == (22, 52)
    assert close((p.lon, p.lat), expect(4, 22, 52, 2 / 6, (1 + 37 / 40) / 6))
    assert p.radius_m == pytest.approx(MILE_M / 40)


@written(bilinear, rural_points)
def test_township_road_address():
    r = parse("22137 Township Road 521, Strathcona County, AB").rural
    p = {p.meridian: p for p in rural_points(r, GRID)}[4]
    assert (p.range, p.township) == (22, 52)
    assert close((p.lon, p.lat), expect(4, 22, 52, (1 + 37 / 40) / 6, 1 / 6))


@written(bilinear, rural_points)
def test_the_two_forms_agree_at_an_intersection():
    # 52100 Range Road 222 = where Range Road 222 meets Township Road 521
    # 22200 Township Road 521 = the same corner seen from the other road
    a = rural_points(parse("52100 Range Road 222").rural, GRID)
    b = rural_points(parse("22200 Township Road 521").rural, GRID)
    pa = {p.meridian: p for p in a}[4]
    pb = {p.meridian: p for p in b}[4]
    assert close((pa.lon, pa.lat), (pb.lon, pb.lat))


@written(bilinear, rural_points)
def test_unknown_spacing_uses_mid_mile_and_wide_radius():
    r = RuralGrid(number="715070", road_kind="range", road=50, prefix=715, units=70,
                  units_per_mile=None)
    p = {p.meridian: p for p in rural_points(r, GRID)}[4]
    assert close((p.lon, p.lat), expect(4, 5, 71, 0 / 6, (5 + 0.5) / 6))
    assert p.radius_m == pytest.approx(MILE_M / 2)


@written(bilinear, rural_points)
@pytest.mark.parametrize("r", [
    RuralGrid("52137", "range", 228, 521, 37, 40),      # road mile digit 8: not a grid road
    RuralGrid("52737", "range", 222, 527, 37, 40),      # prefix mile digit 7
    RuralGrid("12345", "highway", 16, 123, 45, 40),     # highways: later
])
def test_invalid_or_unsupported_give_nothing(r):
    assert rural_points(r, GRID) == []


# ------------------------------------------------------------------ step 4: fitted offset

@written(bilinear, rural_points)
def test_offset_moves_the_point_along_the_road():
    # numbering starts offset_m metres past the cross road (fitted per municipality)
    r = RuralGrid("52137", "range", 222, 521, 37, 80.0, offset_m=100.0)
    p = {p.meridian: p for p in rural_points(r, GRID)}[4]
    assert close((p.lon, p.lat), expect(4, 22, 52, 2 / 6, (1 + 100 / MILE_M + 37 / 80) / 6))
    t = RuralGrid("22137", "township", 521, 221, 37, 80.0, offset_m=100.0)
    q = {p.meridian: p for p in rural_points(t, GRID)}[4]
    assert close((q.lon, q.lat), expect(4, 22, 52, (1 + 100 / MILE_M + 37 / 80) / 6, 1 / 6))
