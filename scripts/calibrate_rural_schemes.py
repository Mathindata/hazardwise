"""Learn each municipality's rural address scheme from the National Address Register.

Alberta rural numbers are "<cross road><units>", but counties differ in
  * how many digits are units (2 or 3), and
  * how many units make one mile (40 in Strathcona; other counties use other spacings).
Guessing per county is fragile, so we measure it. For every NAR rural address we know the true
building point and (for a given digit split) the cross road. So we can measure how far along the
road the house really is from that cross road, and fit, per municipality and per split:

    along (metres from the cross road) = a + b * units          (least squares)

  b  -> metres per unit; units per mile = 1609.344 / b
  a  -> should be near 0 (a large a means the split is wrong)
  the split that leaves the smallest residuals, with sensible a and b, is that county's scheme.

    python scripts/calibrate_rural_schemes.py --nar C:\\path\\to\\NAR
Writes hazardwise/address/data/rural_schemes_ab.csv (small; commit it: the resolver reads it).
"""
from __future__ import annotations

import argparse
import csv
import math
import random
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import build_address_benchmark as nb  # noqa: E402  (NAR readers)
from hazardwise.address.decode import bilinear  # noqa: E402
from hazardwise.address.grid import MILE_M, TownshipGrid  # noqa: E402

M_PER_DEG = 111_320.0


def local(p, origin):
    """(lon, lat) -> metres east, north of origin (flat approximation, fine within ~10 km)."""
    k = math.cos(math.radians(origin[1]))
    return ((p[0] - origin[0]) * M_PER_DEG * k, (p[1] - origin[1]) * M_PER_DEG)


def along_across(kind, road, prefix, truth, grid):
    """Distance of `truth` along the road from the cross road (metres, + = numbering direction)
    and across it, for the best-fitting meridian. None if the grid has no such township."""
    road_a, road_m = divmod(road, 10)
    pre_a, pre_m = divmod(prefix, 10)
    if road_m > 5 or pre_m > 5:
        return None
    if kind == "range":
        rng, twp = road_a, pre_a
        p0 = lambda t: bilinear(t, road_m / 6, pre_m / 6)            # noqa: E731
        p1 = lambda t: bilinear(t, road_m / 6, (pre_m + 1) / 6)      # noqa: E731
    else:
        rng, twp = pre_a, road_a
        p0 = lambda t: bilinear(t, pre_m / 6, road_m / 6)            # noqa: E731
        p1 = lambda t: bilinear(t, (pre_m + 1) / 6, road_m / 6)      # noqa: E731
    best = None
    for m in grid.meridians_with(rng, twp):
        t = grid.get(m, rng, twp)
        a0, a1 = p0(t), p1(t)
        dx, dy = local(a1, a0)
        L = math.hypot(dx, dy)
        tx, ty = local(truth, a0)
        along = (tx * dx + ty * dy) / L
        across = (tx * dy - ty * dx) / L
        if best is None or abs(across) + max(0, -along) < abs(best[1]) + max(0, -best[0]):
            best = (along, across)
    return best


def fit(units: list[int], along: list[float]):
    """Least squares along = a + b*units on the points that fit the road (|across| < 1 km and
    along between -0.5 and 1.5 miles). Returns dict or None."""
    pts = [(u, y) for u, y in zip(units, along)]
    if len(pts) < 8:
        return None
    n = len(pts)
    mu = sum(u for u, _ in pts) / n
    my = sum(y for _, y in pts) / n
    suu = sum((u - mu) ** 2 for u, _ in pts)
    if suu == 0:
        return None
    b = sum((u - mu) * (y - my) for u, y in pts) / suu
    a = my - b * mu
    res = [abs(y - (a + b * u)) for u, y in pts]
    return {"n": n, "a_m": a, "b_m_per_unit": b,
            "units_per_mile": MILE_M / b if b > 0 else float("nan"),
            "median_abs_resid_m": statistics.median(res),
            "share_resid_lt_100m": sum(r < 100 for r in res) / n}


def calibrate(records, grid, min_n=8):
    """records: dicts with csd, number, kind, road, truth (lon, lat). Returns rows per csd."""
    data = defaultdict(lambda: defaultdict(lambda: ([], [], [0, 0])))
    for r in records:
        num = r["number"]
        for split in (2, 3):
            if len(num) <= split:
                continue
            prefix, units = int(num[:-split]), int(num[-split:])
            aa = along_across(r["kind"], r["road"], prefix, r["truth"], grid)
            u_list, a_list, counts = data[r["csd"]][split]
            counts[1] += 1
            if aa and abs(aa[1]) < 1000 and -0.5 * MILE_M < aa[0] < 1.5 * MILE_M:
                u_list.append(units)
                a_list.append(aa[0])
                counts[0] += 1
    out = []
    for csd, splits in data.items():
        row = {"csd": csd}
        best = None
        for split in (2, 3):
            u, y, (ok, tried) = splits[split]
            f = fit(u, y) if len(u) >= min_n else None
            row[f"fits_{split}"] = f"{ok}/{tried}"
            if f:
                f["coverage"] = ok / max(tried, 1)
                # score: most addresses that land on the road AND small residuals, a near 0
                f["score"] = f["coverage"] * f["share_resid_lt_100m"] - abs(f["a_m"]) / 5000
                row[f"upm_{split}"] = round(f["units_per_mile"], 1)
                row[f"resid_{split}"] = round(f["median_abs_resid_m"], 1)
                if best is None or f["score"] > best[1]["score"]:
                    best = (split, f)
        if best:
            split, f = best
            row.update({"unit_digits": split, "units_per_mile": round(f["units_per_mile"], 1),
                        "offset_m": round(f["a_m"], 1), "median_resid_m": round(f["median_abs_resid_m"], 1),
                        "share_resid_lt_100m": round(f["share_resid_lt_100m"], 3),
                        "coverage": round(f["coverage"], 3), "n_fit": f["n"]})
        out.append(row)
    return sorted(out, key=lambda r: -int(r.get("n_fit", 0)))


class PlaceCollector:
    """Where each municipality and postal area really is: a capped random sample of building
    points per key, summarised as median position and the radius holding 90% of buildings."""

    CAP = {"csd": 3000, "fsa": 3000, "postal": 200}

    def __init__(self, seed: int = 3):
        self.pts: dict[tuple, list] = defaultdict(list)
        self.seen: dict[tuple, int] = defaultdict(int)
        self.rnd = random.Random(seed)

    def add(self, kind: str, key: str, lon: float, lat: float):
        if not key:
            return
        k = (kind, key)
        self.seen[k] += 1
        bucket, cap = self.pts[k], self.CAP[kind]
        if len(bucket) < cap:
            bucket.append((lon, lat))
        else:                                    # reservoir sampling keeps it uniform
            j = self.rnd.randrange(self.seen[k])
            if j < cap:
                bucket[j] = (lon, lat)

    def rows(self, min_n: int = 3):
        from hazardwise.address.grid import distance_m
        for (kind, key), pts in sorted(self.pts.items()):
            if len(pts) < min_n:
                continue
            lon = statistics.median(p[0] for p in pts)
            lat = statistics.median(p[1] for p in pts)
            d = sorted(distance_m((lon, lat), p) for p in pts)
            yield {"kind": kind, "key": key, "lat": round(lat, 5), "lon": round(lon, 5),
                   "n": self.seen[(kind, key)], "r90_m": round(d[int(0.9 * (len(d) - 1))])}


def nar_records(nar_root: Path, exclude: set[str] = frozenset(), places: PlaceCollector | None = None):
    locs = nb.load_locations(nb.find_files(nar_root, "Location"))
    seen = set()
    for r in nb.read_rows(nb.find_files(nar_root, "Address")):
        loc = locs.get(r.get("LOC_GUID"))
        if not loc or r.get("LOC_GUID") in exclude:
            continue
        if places is not None and r["LOC_GUID"] not in seen:
            pc = (r.get("MAIL_POSTAL_CODE") or "").replace(" ", "").upper()
            places.add("csd", (r.get("CSD_ENG_NAME") or "").strip(), loc["lon"], loc["lat"])
            if len(pc) == 6:
                places.add("fsa", pc[:3], loc["lon"], loc["lat"])
                places.add("postal", f"{pc[:3]} {pc[3:]}", loc["lon"], loc["lat"])
        num = (r.get("CIVIC_NO") or "").strip()
        if r.get("APT_NO_LABEL") or not re.fullmatch(r"\d{4,6}", num):
            seen.add(r["LOC_GUID"])
            continue
        street = nb.street_of(r)
        m = nb.ROAD_WORDS.search(street)
        if not m or r["LOC_GUID"] in seen:
            seen.add(r["LOC_GUID"])
            continue
        seen.add(r["LOC_GUID"])
        kind = "range" if m.group(1).upper().startswith(("RANGE", "RGE")) else "township"
        yield {"csd": (r.get("CSD_ENG_NAME") or "").strip(), "number": num, "kind": kind,
               "road": int(m.group(2).replace("-", "")), "truth": (loc["lon"], loc["lat"])}


COLS = ["csd", "unit_digits", "units_per_mile", "offset_m", "median_resid_m",
        "share_resid_lt_100m", "coverage", "n_fit", "fits_2", "upm_2", "resid_2",
        "fits_3", "upm_3", "resid_3"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--nar", required=True)
    ap.add_argument("--grid", default="data/ats/townships.geojson")
    ap.add_argument("--out", default="hazardwise/address/data/rural_schemes_ab.csv")
    ap.add_argument("--exclude", default="benchmarks/address_ab.csv",
                    help="benchmark CSV whose buildings are left out of the fit (held out); "
                         "pass '' to use every address")
    a = ap.parse_args(argv)
    grid = TownshipGrid.from_geojson(a.grid)
    exclude = set()
    if a.exclude and Path(a.exclude).exists():
        exclude = {r["loc_guid"] for r in csv.DictReader(open(a.exclude, encoding="utf-8"))}
        print(f"holding out {len(exclude):,} benchmark buildings from the fit")
    places = PlaceCollector()
    recs = list(nar_records(Path(a.nar), exclude, places))
    print(f"{len(recs):,} rural addresses with building points")
    pout = Path(a.out).parent / "places_ab.csv"
    pout.parent.mkdir(parents=True, exist_ok=True)
    prow = list(places.rows())
    with open(pout, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["kind", "key", "lat", "lon", "n", "r90_m"])
        w.writeheader()
        w.writerows(prow)
    print(f"saved {pout}: {sum(r['kind'] == 'csd' for r in prow)} municipalities, "
          f"{sum(r['kind'] == 'fsa' for r in prow)} postal areas, "
          f"{sum(r['kind'] == 'postal' for r in prow)} postal codes")
    rows = calibrate(recs, grid)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    print(f"saved {out}: {len(rows)} municipalities\n")
    print(f"{'municipality':34s} digits  units/mile  offset_m  resid_m  <100m  coverage  n")
    for r in rows[:40]:
        if "unit_digits" in r:
            print(f"{r['csd'][:34]:34s} {r['unit_digits']:>5}  {r['units_per_mile']:>10}  "
                  f"{r['offset_m']:>8}  {r['median_resid_m']:>7}  {r['share_resid_lt_100m']:>5}  "
                  f"{r['coverage']:>8}  {r['n_fit']}")
        else:
            print(f"{r['csd'][:34]:34s}  no fit  (2-digit {r.get('fits_2')}, 3-digit {r.get('fits_3')})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
