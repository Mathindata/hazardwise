"""Download the Alberta Township System township polygons (ATS v4.1, Open Government Licence - Alberta).

    python scripts/fetch_ats_grid.py                      # -> data/ats/townships.geojson
    python scripts/fetch_ats_grid.py --out other/path.geojson

Source: Government of Alberta map service (fields M = meridian, RGE = range, TWP = township).
The service returns at most 1000 features per request, so we page through with resultOffset.
About 7,000 townships, a few MB. Takes a minute or two.
"""
from __future__ import annotations

import argparse
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

SERVICE = "https://geospatial.alberta.ca/titan/rest/services/base/alberta_township_system/MapServer"
LAYER = 7          # "ATS Township Index Outline 1" (polygon; fields M, RGE, TWP)
PAGE = 1000


def get_json(url: str, tries: int = 4) -> dict:
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "HazardWise/0.2 (ATS grid)"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except Exception as exc:  # network hiccup: wait and retry
            if i == tries - 1:
                raise
            print(f"  retry after error: {exc}")
            time.sleep(3 * (i + 1))
    raise RuntimeError("unreachable")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/ats/townships.geojson")
    ap.add_argument("--layer", type=int, default=LAYER)
    a = ap.parse_args()

    base = f"{SERVICE}/{a.layer}/query"
    count = get_json(base + "?" + urllib.parse.urlencode(
        {"where": "1=1", "returnCountOnly": "true", "f": "json"}))["count"]
    print(f"{count} township polygons in layer {a.layer}")

    feats, offset = [], 0
    while offset < count:
        q = {"where": "1=1", "outFields": "M,RGE,TWP", "returnGeometry": "true",
             "outSR": "4326", "orderByFields": "OBJECTID", "resultOffset": offset,
             "resultRecordCount": PAGE, "geometryPrecision": "6", "f": "geojson"}
        page = get_json(base + "?" + urllib.parse.urlencode(q)).get("features", [])
        if not page:
            break
        feats += page
        offset += len(page)
        print(f"  {offset}/{count}")

    keys = {(f["properties"]["M"], f["properties"]["RGE"], f["properties"]["TWP"]) for f in feats}
    print(f"{len(feats)} features, {len(keys)} distinct townships, "
          f"meridians {sorted({k[0] for k in keys})}")
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"type": "FeatureCollection", "features": feats}), encoding="utf-8")
    print(f"saved {out} ({out.stat().st_size / 1e6:.1f} MB)")

    # quick self-check with the grid loader
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from hazardwise.address.grid import TownshipGrid
    g = TownshipGrid.from_geojson(out)
    t = g.get(4, 22, 52)     # Strathcona County area, east of Edmonton
    print("check W4 R22 T52 corners:", t)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
