"""The calibration must recover known schemes from noisy synthetic houses."""
import importlib.util
import random
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from hazardwise.address.decode import bilinear  # noqa: E402
from hazardwise.address.grid import MILE_M, TownshipGrid  # noqa: E402

spec = importlib.util.spec_from_file_location("cal", ROOT / "scripts" / "calibrate_rural_schemes.py")
cal = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cal)

GRID = TownshipGrid.synthetic(meridians=(4,))
M_PER_DEG = 111_320.0


def house(rnd, twp, twp_mile, rng, rng_mile, frac, setback_m):
    """A house on Range Road <rng><rng_mile>, `frac` of a mile north of Township Road
    <twp><twp_mile>, set back `setback_m` metres east or west of the road."""
    t = GRID.get(4, rng, twp)
    lon, lat = bilinear(t, rng_mile / 6, (twp_mile + frac) / 6)
    side = rnd.choice((-1, 1))
    lon += side * setback_m / (M_PER_DEG * 0.656)          # cos(49 deg) in the synthetic grid
    lat += rnd.gauss(0, 15) / M_PER_DEG                      # driveway vs house along the road
    return lon, lat


def make(rnd, csd, n, twp_range, digits, upm):
    recs = []
    for _ in range(n):
        twp = rnd.randint(*twp_range)
        tm, rng, rm = rnd.randint(0, 5), rnd.randint(1, 25), rnd.randint(0, 5)
        units = rnd.randint(1, upm - 1)
        number = f"{twp * 10 + tm}{units:0{digits}d}"
        truth = house(rnd, twp, tm, rng, rm, units / upm, rnd.uniform(30, 250))
        recs.append({"csd": csd, "number": number, "kind": "range", "road": rng * 10 + rm,
                     "truth": truth})
    return recs


def test_recovers_each_county_scheme():
    rnd = random.Random(1)
    recs = (make(rnd, "Strathcona-like", 120, (40, 60), 2, 40)        # 52137 style
            + make(rnd, "South 3-digit", 120, (5, 9), 3, 100)          # 93076 style (twp road 93)
            + make(rnd, "Six digit", 120, (25, 35), 3, 200))           # 283205 style
    rows = {r["csd"]: r for r in cal.calibrate(recs, GRID)}
    for csd, digits, upm in (("Strathcona-like", 2, 40), ("South 3-digit", 3, 100),
                             ("Six digit", 3, 200)):
        r = rows[csd]
        assert r["unit_digits"] == digits, r
        assert r["units_per_mile"] == pytest.approx(upm, rel=0.05), r
        assert abs(r["offset_m"]) < 30, r
        assert r["median_resid_m"] < 30, r


def test_fit_math():
    f = cal.fit(list(range(10)), [5 + 40.2 * u for u in range(10)])
    assert f["a_m"] == pytest.approx(5) and f["b_m_per_unit"] == pytest.approx(40.2)
    assert f["units_per_mile"] == pytest.approx(MILE_M / 40.2)
