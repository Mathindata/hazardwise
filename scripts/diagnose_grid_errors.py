"""Why are grid errors large? Split each error into ALONG the road and ACROSS the road.

    python scripts/run_address_benchmark.py --method grid      (first, to make results/grid.csv)
    python scripts/diagnose_grid_errors.py

The idea: a rural address marks where the driveway meets the road. The NAR point is the house.
  * A house set back from the road gives an error ACROSS the road (east-west for a range road,
    north-south for a township road). That is not a decoding mistake.
  * Reading the number wrongly (wrong units per mile, wrong cross road) moves the point ALONG
    the road. A steady signed offset along the road points to a systematic misreading.
Range roads run north-south, so for them: along = north-south difference, across = east-west.
Township roads: the other way round.
"""
from __future__ import annotations

import argparse
import csv
import math
import statistics
from collections import Counter, defaultdict

M_PER_DEG_LAT = 111_320.0


def parts(r) -> tuple[float, float]:
    """(along, across) in metres, truth minus prediction; along positive = north (range road)
    or west (township road)."""
    tl, tn = float(r["true_lat"]), float(r["true_lon"])
    pl, pn = float(r["pred_lat"]), float(r["pred_lon"])
    north = (tl - pl) * M_PER_DEG_LAT
    west = -(tn - pn) * M_PER_DEG_LAT * math.cos(math.radians(tl))
    return (north, west) if r["road_kind"] == "range" else (west, north)


def q(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(p * len(xs)))] if xs else float("nan")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default="benchmarks/results/grid.csv")
    a = ap.parse_args()
    rows = [r for r in csv.DictReader(open(a.results, encoding="utf-8"))
            if r["case_kind"] == "rural_grid" and r["variant"] == "clean"]
    found = [r for r in rows if r["found"] == "1" and r.get("pred_lat")]
    print(f"{len(rows)} clean rural cases, {len(found)} with a point\n")

    print("Not found, by reason:")
    for why, n in Counter(r["method_text"].split(" (")[0] for r in rows if r["found"] != "1").most_common():
        print(f"  {n:4d}  {why}")

    near = [parts(r) for r in found if float(r["error_m"]) <= 5000]
    al, ac = [abs(x) for x, _ in near], [abs(y) for _, y in near]
    print(f"\nErrors up to 5 km ({len(near)} cases), metres:")
    print(f"  |along road|   median {statistics.median(al):7.0f}   75% {q(al, .75):7.0f}   90% {q(al, .9):7.0f}")
    print(f"  |across road|  median {statistics.median(ac):7.0f}   75% {q(ac, .75):7.0f}   90% {q(ac, .9):7.0f}")
    print(f"  signed along   median {statistics.median([x for x, _ in near]):7.0f}   (steady offset -> misreading)")
    for kind in ("range", "township"):
        k = [parts(r) for r in found if r["road_kind"] == kind and float(r["error_m"]) <= 5000]
        if k:
            print(f"  {kind:8s} roads: n={len(k):3d}  median |along| {statistics.median(abs(x) for x, _ in k):6.0f}"
                  f"  median |across| {statistics.median(abs(y) for _, y in k):6.0f}")

    by = defaultdict(list)
    for r in rows:
        by[r["csd"]].append(r)
    print("\nBy municipality (clean cases): n, found, median error m, share > 5 km")
    stats = []
    for csd, g in by.items():
        errs = [float(r["error_m"]) for r in g if r["found"] == "1"]
        far = sum(e > 5000 for e in errs)
        stats.append((-(far + len(g) - len(errs)), csd, len(g), len(errs),
                      statistics.median(errs) if errs else float("nan"), far))
    for _, csd, n, f, med, far in sorted(stats)[:25]:
        print(f"  {csd[:38]:38s} n={n:3d} found={f:3d} median={med:8.0f}  >5km={far}")

    print("\nTen worst (input -> error):")
    for r in sorted(found, key=lambda r: -float(r["error_m"]))[:10]:
        print(f"  {float(r['error_m']):9.0f} m  {r['input']}")
    print("\nTen typical (closest to the median):")
    med = statistics.median(float(r["error_m"]) for r in found)
    for r in sorted(found, key=lambda r: abs(float(r["error_m"]) - med))[:10]:
        al_, ac_ = parts(r)
        print(f"  {float(r['error_m']):7.0f} m  along {al_:7.0f}  across {ac_:7.0f}  {r['input']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
