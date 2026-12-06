"""Measure geocoding methods on the address benchmark (benchmarks/address_ab.csv).

    python scripts/run_address_benchmark.py --method grid                 # offline, seconds
    python scripts/run_address_benchmark.py --method old --limit 100      # online, ~3 s/address
    python scripts/run_address_benchmark.py --method grid --method old    # both, one table

Methods
  grid  parse + your decoder (rural_points / lld_point) on the real ATS grid. A rural address
        can give one candidate per meridian; until the scoring step exists we report the
        candidate CLOSEST TO THE TRUTH ("oracle") and count how often there was more than one.
        So grid numbers are an upper bound on what scoring can reach. Say so when you quote them.
  old   the current RuralAwareGeocoder (Nominatim + Photon, online). Results are cached in
        benchmarks/cache/old_geocoder.json, so a second run costs nothing.

Output
  benchmarks/results/<method>.csv     one row per case: found, error in metres, method text
  benchmarks/results/summary.md       table by case kind and variant
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hazardwise.address.decode import lld_point, rural_points  # noqa: E402
from hazardwise.address.grid import TownshipGrid, distance_m  # noqa: E402
from hazardwise.address.parse import parse  # noqa: E402
from hazardwise.address.schemes import SchemeTable  # noqa: E402
from hazardwise.address.score import Places, choose  # noqa: E402

THRESHOLDS = (100, 500, 1000, 5000)


def run_grid(rows, grid, table=None, places=None):
    """Returns (oracle rows, scored rows): the closest-to-truth candidate, and the one the
    scoring step picks from the municipality / postal code alone."""
    out, scored = [], []
    for r in rows:
        truth = (float(r["true_lon"]), float(r["true_lat"]))
        a = parse(r["input"])
        cands = []
        if a.lld:
            p = lld_point(a.lld, grid)
            cands = [p] if p else []
        elif a.rural:
            pairs = table.apply(a.rural, a.locality) if table else [(a.rural, None)]
            for rr, sc in pairs:
                for p in rural_points(rr, grid):
                    if sc:
                        p.radius_m = max(p.radius_m, sc.radius_m)
                    p.method = f"{p.method} | {rr.scheme}"
                    cands.append(p)
        if not cands:
            why = f"no grid candidate (parsed as {a.kind})"
            if a.rural:
                rr = a.rural
                if rr.road_kind == "highway":
                    why = "highway address (not decoded yet)"
                elif rr.road % 10 > 5 or rr.prefix % 10 > 5:
                    why = f"mile digit > 5 (road {rr.road}, cross road {rr.prefix})"
                else:
                    why = f"township not in grid (road {rr.road}, cross road {rr.prefix})"
            miss = {**r, "found": 0, "error_m": "", "n_candidates": 0, "radius_m": "",
                    "pred_lat": "", "pred_lon": "", "road_kind": getattr(a.rural, "road_kind", ""),
                    "method_text": why}
            out.append(miss)
            scored.append({**miss, "confident": 0})
            continue
        best = min(cands, key=lambda p: distance_m((p.lon, p.lat), truth))
        out.append({**r, "found": 1, "error_m": round(distance_m((best.lon, best.lat), truth), 1),
                    "n_candidates": len(cands), "radius_m": round(best.radius_m, 1),
                    "pred_lat": round(best.lat, 6), "pred_lon": round(best.lon, 6),
                    "road_kind": getattr(a.rural, "road_kind", "lld" if a.lld else ""),
                    "method_text": best.method})
        ch = choose(cands, a, places or Places([]))
        p = ch.best
        scored.append({**out[-1], "error_m": round(distance_m((p.lon, p.lat), truth), 1),
                       "radius_m": round(p.radius_m, 1), "pred_lat": round(p.lat, 6),
                       "pred_lon": round(p.lon, 6), "confident": int(ch.confident),
                       "method_text": f"{p.method} | {ch.reason}"})
    return out, scored


def run_old(rows, cache_path: Path):
    from hazardwise.geocoding.geocoder import NominatimGeocoder
    from hazardwise.geocoding.rural import RuralAwareGeocoder
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
    geo = RuralAwareGeocoder(base=NominatimGeocoder())
    out = []
    for i, r in enumerate(rows, 1):
        truth = (float(r["true_lon"]), float(r["true_lat"]))
        key = r["input"]
        if key not in cache:
            try:
                g = geo.geocode(key)
                cache[key] = {"lon": g.longitude, "lat": g.latitude, "method": g.method,
                              "confidence": g.confidence}
            except Exception as exc:
                cache[key] = {"error": str(exc)[:300]}
            time.sleep(1.0)   # be polite to Photon too (Nominatim already waits 1.1 s)
            if i % 10 == 0:
                cache_path.write_text(json.dumps(cache, indent=0), encoding="utf-8")
                print(f"  {i}/{len(rows)}")
        c = cache[key]
        if "error" in c:
            out.append({**r, "found": 0, "error_m": "", "n_candidates": 0, "radius_m": "",
                        "method_text": c["error"]})
        else:
            out.append({**r, "found": 1, "error_m": round(distance_m((c["lon"], c["lat"]), truth), 1),
                        "n_candidates": 1, "radius_m": "", "method_text": c["method"]})
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(cache, indent=0), encoding="utf-8")
    return out


def summarize(results: dict[str, list[dict]]) -> str:
    lines = ["# Address benchmark", "",
             "Error = distance from the returned point to the NAR building point. "
             "'found' = the method returned any point. Shares within a distance are of ALL cases "
             "(not found counts as a miss).", ""]
    hdr = ("| Method | Kind | Variant | n | found | " + " | ".join(f"<= {t} m" for t in THRESHOLDS)
           + " | median error (m) | >1 candidate | confident |")
    lines += [hdr, "|" + "---|" * (hdr.count("|") - 1)]
    for method, rows in results.items():
        groups = defaultdict(list)
        for r in rows:
            groups[(r["case_kind"], r["variant"])].append(r)
            groups[(r["case_kind"], "all")].append(r)
        for (kind, var), g in sorted(groups.items()):
            n = len(g)
            errs = [float(r["error_m"]) for r in g if r["found"]]
            share = [sum(e <= t for e in errs) / n for t in THRESHOLDS]
            multi = sum(1 for r in g if int(r["n_candidates"] or 0) > 1)
            conf = (f"{sum(int(r.get('confident') or 0) for r in g) / n:.0%}"
                    if "confident" in g[0] else "")
            lines.append(f"| {method} | {kind} | {var} | {n} | {len(errs) / n:.0%} | "
                         + " | ".join(f"{s:.0%}" for s in share)
                         + f" | {statistics.median(errs):,.0f} | {multi} | {conf} |" if errs else
                         f"| {method} | {kind} | {var} | {n} | 0% | " + " | ".join("0%" for _ in THRESHOLDS)
                         + f" | - | {multi} | {conf} |")
    sc = [r for r in results.get("grid_scored", []) if r["case_kind"] == "rural_grid"]
    if sc:
        lines += ["", "## How far to trust a confident pick (rural, all variants)", "",
                  "| Pick | n | <= 500 m | <= 1000 m | median error (m) |", "|---|---:|---:|---:|---:|"]
        for label, g in (("confident", [r for r in sc if r.get("confident") == 1]),
                         ("not confident", [r for r in sc if r.get("confident") != 1 and r["found"]])):
            e = [float(r["error_m"]) for r in g if r["found"]]
            if e:
                lines.append(f"| {label} | {len(e)} | {sum(x <= 500 for x in e) / len(e):.0%} | "
                             f"{sum(x <= 1000 for x in e) / len(e):.0%} | {statistics.median(e):,.0f} |")
    if "grid" in results:
        lines += ["", "grid = best case: when an address fits several candidates, the one closest to "
                  "the truth (oracle). grid_scored = the candidate the scoring step picks from the "
                  "municipality and postal code alone; this is the honest number. 'confident' = share "
                  "of cases where the scoring step was sure of its pick."]
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bench", default="benchmarks/address_ab.csv")
    ap.add_argument("--grid", default="data/ats/townships.geojson")
    ap.add_argument("--method", action="append", choices=["grid", "old"])
    ap.add_argument("--limit", type=int, help="first N rows only")
    ap.add_argument("--kind", choices=["rural_grid", "lld", "civic"], help="one case kind only")
    ap.add_argument("--variant", help="one variant only, e.g. clean")
    ap.add_argument("--out", default="benchmarks/results")
    ap.add_argument("--no-schemes", action="store_true",
                    help="ignore the fitted municipality schemes (old fixed 40-per-mile rule)")
    a = ap.parse_args(argv)
    methods = a.method or ["grid"]

    rows = list(csv.DictReader(open(a.bench, encoding="utf-8")))
    if a.kind:
        rows = [r for r in rows if r["case_kind"] == a.kind]
    if a.variant:
        rows = [r for r in rows if r["variant"] == a.variant]
    if a.limit:
        rows = rows[:a.limit]
    print(f"{len(rows)} cases")

    results = {}
    if "grid" in methods:
        grid = TownshipGrid.from_geojson(a.grid)
        print(f"grid: {len(grid)} townships")
        table = None if a.no_schemes else SchemeTable.load()
        if table is not None and not table.schemes:
            print("no scheme table found (run calibrate_rural_schemes.py); using the fixed rule")
            table = None
        places = Places.load()
        if not places.csd:
            print("no places table found (run calibrate_rural_schemes.py); scoring has no hints")
        results["grid"], results["grid_scored"] = run_grid(rows, grid, table, places)
    if "old" in methods:
        results["old"] = run_old(rows, Path(a.out).parent / "cache" / "old_geocoder.json")

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for m, res in results.items():
        with open(out / f"{m}.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(res[0].keys()))
            w.writeheader()
            w.writerows(res)
    md = summarize(results)
    (out / "summary.md").write_text(md, encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
