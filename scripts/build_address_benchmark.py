"""Build an address benchmark for Alberta from the National Address Register (NAR).

The NAR (Statistics Canada, Open Licence) lists civic addresses with the coordinates of the
BUILDING. That gives ground truth: we know where each address really is, so we can measure how
far each geocoder lands from it.

    python scripts/build_address_benchmark.py --nar C:\\path\\to\\unzipped\\NAR
    python scripts/build_address_benchmark.py --nar ... --rural 400 --lld 200 --civic 200

Input:  the unzipped NAR download. The script looks for CSV files whose names contain
        "Address" and "Location" (any sub-folder), and joins them on LOC_GUID.
Output: benchmarks/address_ab.csv   (one row per test case; safe to commit, it is open data)

Ground truth is the building point: BG_LATITUDE/BG_LONGITUDE when the release has them, else
BG_X/BG_Y converted from EPSG:3347 (Statistics Canada Lambert). Never REPPOINT/BF_REPPOINT:
those are street-segment centres, which on a rural road can be a mile away from the house.

Each true address becomes several inputs (the "variant" column), to test messy typing:
    clean        52137 Range Road 222, Strathcona County, AB
    abbrev       52137 Rge Rd 222, Strathcona County, AB
    mailing      RR 2 Site 5 Box 12, 52137 Range Road 222, Strathcona County, AB T8B 1A1
    no_town      52137 Range Road 222, AB
    lower_typo   52137 range road 222, strathcnoa county, ab     (two letters swapped)
"""
from __future__ import annotations

import argparse
import csv
import random
import re
import sys
from collections import defaultdict
from pathlib import Path

csv.field_size_limit(10_000_000)
AB = "48"
ROAD_WORDS = re.compile(r"\b(RANGE\s*ROAD|RGE\s*RD|TOWNSHIP\s*ROAD|TWP\s*RD)\b\s*(\d{1,3}(?:-\d)?)", re.I)


def find_files(root: Path, word: str) -> list[Path]:
    files = sorted(p for p in root.rglob("*.csv") if word.lower() in p.name.lower())
    ab = [p for p in files if f"_{AB}" in p.stem or "ab" in p.stem.lower().split("_")]
    return ab or files


def read_rows(paths: list[Path]):
    for p in paths:
        with open(p, newline="", encoding="utf-8-sig", errors="replace") as f:
            yield from csv.DictReader(f)


def to_float(x) -> float | None:
    try:
        return float(x) if x not in (None, "") else None
    except ValueError:
        return None


class Lambert3347:
    """EPSG:3347 (x, y) -> (lon, lat), only built if the release lacks BG_LATITUDE."""
    def __init__(self):
        from pyproj import Transformer
        self.t = Transformer.from_crs(3347, 4326, always_xy=True)

    def __call__(self, x, y):
        return self.t.transform(x, y)


def load_locations(paths: list[Path]) -> dict[str, dict]:
    """LOC_GUID -> {lon, lat, dls...} for Alberta buildings with a usable building point."""
    locs, conv, skipped = {}, None, 0
    for r in read_rows(paths):
        if r.get("PROV_CODE", AB) not in (AB, "AB", ""):
            continue
        lat, lon = to_float(r.get("BG_LATITUDE")), to_float(r.get("BG_LONGITUDE"))
        if lat is None or lon is None:
            x, y = to_float(r.get("BG_X")), to_float(r.get("BG_Y"))
            if x is None or y is None:
                skipped += 1
                continue
            conv = conv or Lambert3347()
            lon, lat = conv(x, y)
        if not (48.9 <= lat <= 60.1 and -120.1 <= lon <= -109.9):   # not in Alberta: bad point
            skipped += 1
            continue
        locs[r["LOC_GUID"]] = {
            "lat": round(lat, 6), "lon": round(lon, 6),
            "lsd": r.get("BG_DLS_LSD", ""), "qtr": r.get("BG_DLS_QTR", ""),
            "sec": r.get("BG_DLS_SCTN", ""), "twp": r.get("BG_DLS_TWNSHP", ""),
            "rge": r.get("BG_DLS_RNG", ""), "mer": r.get("BG_DLS_MRD", ""),
        }
    print(f"  {len(locs):,} Alberta building points ({skipped:,} skipped: no or bad point)")
    return locs


def street_of(r: dict) -> str:
    """Full street text. NAR splits name / type / direction; for grid roads the type may hold
    'RANGE ROAD' and the name the number, or the name may hold everything. Try both orders."""
    name, typ, d = (r.get(k, "").strip() for k in
                    ("OFFICIAL_STREET_NAME", "OFFICIAL_STREET_TYPE", "OFFICIAL_STREET_DIR"))
    for s in (f"{typ} {name}", f"{name} {typ}"):
        if ROAD_WORDS.search(s):
            return " ".join(s.split() + ([d] if d else []))
    return " ".join(x for x in (name, typ, d) if x)


def nice_road(s: str) -> str:
    m = ROAD_WORDS.search(s)
    kind = "Range Road" if m.group(1).upper().startswith(("RANGE", "RGE")) else "Township Road"
    return f"{kind} {m.group(2)}"


def swap_two_letters(word: str, rnd: random.Random) -> str:
    letters = [i for i in range(len(word) - 1) if word[i].isalpha() and word[i + 1].isalpha()]
    if not letters:
        return word
    i = rnd.choice(letters)
    return word[:i] + word[i + 1] + word[i] + word[i + 2:]


def variants(civic: str, road: str, town: str, postal: str, rnd: random.Random) -> dict[str, str]:
    abbrev = road.replace("Range Road", "Rge Rd").replace("Township Road", "Twp Rd")
    pc = f" {postal}" if postal else ""
    big = max(town.split(), key=len) if town else ""
    typo_town = town.replace(big, swap_two_letters(big, rnd)) if big else town
    return {
        "clean": f"{civic} {road}, {town}, AB",
        "abbrev": f"{civic} {abbrev}, {town}, AB",
        "mailing": f"RR 2 Site 5 Box 12, {civic} {road}, {town}, AB{pc}",
        "no_town": f"{civic} {road}, AB",
        "lower_typo": f"{civic} {road}, {typo_town}, ab".lower(),
    }


def lld_text(loc: dict) -> str | None:
    try:
        sec, twp, rge, mer = (int(loc[k]) for k in ("sec", "twp", "rge", "mer"))
    except (ValueError, TypeError):
        return None
    if not (1 <= sec <= 36 and 1 <= twp <= 126 and mer in (4, 5, 6)):
        return None
    lsd, qtr = loc.get("lsd", "").strip(), loc.get("qtr", "").strip().upper()
    if lsd.isdigit() and 1 <= int(lsd) <= 16:
        return f"LSD {int(lsd)}-{sec}-{twp}-{rge}-W{mer}"
    if qtr in ("NE", "NW", "SE", "SW"):
        return f"{qtr}-{sec}-{twp}-{rge}-W{mer}"
    return f"{sec}-{twp}-{rge}-W{mer}"


def stratified(cases: list[dict], n: int, rnd: random.Random) -> list[dict]:
    """Up to n cases spread over municipalities, so one big county does not dominate."""
    by_town = defaultdict(list)
    for c in cases:
        by_town[c["csd"]].append(c)
    for v in by_town.values():
        rnd.shuffle(v)
    out, towns = [], sorted(by_town)
    while len(out) < n and any(by_town.values()):
        for t in towns:
            if by_town[t] and len(out) < n:
                out.append(by_town[t].pop())
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--nar", required=True, help="folder with the unzipped NAR CSV files")
    ap.add_argument("--out", default="benchmarks/address_ab.csv")
    ap.add_argument("--rural", type=int, default=400)
    ap.add_argument("--lld", type=int, default=200)
    ap.add_argument("--civic", type=int, default=200)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args(argv)
    rnd = random.Random(a.seed)
    root = Path(a.nar)

    loc_files, addr_files = find_files(root, "Location"), find_files(root, "Address")
    if not loc_files or not addr_files:
        print(f"Could not find Address and Location CSV files under {root}")
        return 2
    print("Location files:", [p.name for p in loc_files])
    print("Address files: ", [p.name for p in addr_files])
    locs = load_locations(loc_files)

    rural, civic, seen_loc = [], [], set()
    for r in read_rows(addr_files):
        if r.get("PROV_CODE", AB) not in (AB, "AB", ""):
            continue
        loc = locs.get(r.get("LOC_GUID"))
        if not loc or r.get("APT_NO_LABEL"):          # one case per building, skip units
            continue
        num = (r.get("CIVIC_NO") or "").strip()
        town = (r.get("CSD_ENG_NAME") or "").strip()
        postal = (r.get("MAIL_POSTAL_CODE") or "").strip()
        street = street_of(r)
        # survey (DLS) fields: in the Address file since the 2025-26 releases, Location before
        dls = {k: (r.get(f) or loc.get(k, "")) for k, f in (
            ("lsd", "BG_DLS_LSD"), ("qtr", "BG_DLS_QTR"), ("sec", "BG_DLS_SCTN"),
            ("twp", "BG_DLS_TWNSHP"), ("rge", "BG_DLS_RNG"), ("mer", "BG_DLS_MRD"))}
        base = {"csd": town, "postal": postal, "true_lat": loc["lat"], "true_lon": loc["lon"],
                "loc_guid": r["LOC_GUID"], "_loc": {**loc, **{k: v for k, v in dls.items() if v}}}
        if ROAD_WORDS.search(street) and re.fullmatch(r"\d{5,6}", num):
            rural.append({**base, "civic": num, "road": nice_road(street)})
        elif num and street and r["LOC_GUID"] not in seen_loc:
            civic.append({**base, "civic": num + (r.get("CIVIC_NO_SUFFIX") or ""),
                          "road": street.title()})
        seen_loc.add(r["LOC_GUID"])
    print(f"  {len(rural):,} rural grid addresses, {len(civic):,} other civic addresses")

    rows, k = [], 0
    for c in stratified(rural, a.rural, rnd):
        for var, text in variants(c["civic"], c["road"], c["csd"].title(), c["postal"], rnd).items():
            k += 1
            rows.append({"id": k, "case_kind": "rural_grid", "variant": var, "input": text,
                         **{f: c[f] for f in ("true_lat", "true_lon", "csd", "postal", "loc_guid")}})
    lld_pool = [c for c in rural + civic if lld_text(c["_loc"])]
    for c in stratified(lld_pool, a.lld, rnd):
        k += 1
        rows.append({"id": k, "case_kind": "lld", "variant": "clean", "input": lld_text(c["_loc"]),
                     **{f: c[f] for f in ("true_lat", "true_lon", "csd", "postal", "loc_guid")}})
    for c in stratified(civic, a.civic, rnd):
        k += 1
        rows.append({"id": k, "case_kind": "civic", "variant": "clean",
                     "input": f"{c['civic']} {c['road']}, {c['csd'].title()}, AB",
                     **{f: c[f] for f in ("true_lat", "true_lon", "csd", "postal", "loc_guid")}})

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cols = ["id", "case_kind", "variant", "input", "true_lat", "true_lon", "csd", "postal", "loc_guid"]
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    counts = defaultdict(int)
    for r in rows:
        counts[r["case_kind"]] += 1
    print(f"saved {out}: {len(rows)} rows {dict(counts)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
