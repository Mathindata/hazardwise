"""End-to-end test of the benchmark builder and runner on a tiny fake NAR extract."""
import csv
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# real corners of W4 R22 T52 (from the ATS v4.1 download)
TOWNSHIP = {"M": 4, "RGE": 22, "TWP": 52, "ring": [
    [-113.098983, 53.453705], [-113.246327, 53.453883], [-113.246375, 53.541104],
    [-113.098957, 53.540965], [-113.098983, 53.453705]]}


def write_csv(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


@pytest.fixture
def nar(tmp_path):
    d = tmp_path / "NAR" / "Addresses"
    d.mkdir(parents=True)
    (tmp_path / "NAR" / "Locations").mkdir()
    blank = {"BG_LATITUDE": "", "BG_LONGITUDE": "", "BG_X": "", "BG_Y": "",
             "BG_DLS_LSD": "", "BG_DLS_QTR": "", "BG_DLS_SCTN": "", "BG_DLS_TWNSHP": "",
             "BG_DLS_RNG": "", "BG_DLS_MRD": ""}
    locs = [
        # rural house near 52137 Range Road 222 (decoder gives ~53.48176, -113.14810)
        {"LOC_GUID": "L1", "PROV_CODE": "48", **blank, "BG_LATITUDE": "53.48190",
         "BG_LONGITUDE": "-113.14830", "BG_DLS_QTR": "NE", "BG_DLS_SCTN": "10",
         "BG_DLS_TWNSHP": "52", "BG_DLS_RNG": "22", "BG_DLS_MRD": "4"},
        # a town building given only in EPSG:3347 metres (converted by the builder)
        {"LOC_GUID": "L2", "PROV_CODE": "48", **blank},
        # bad point (in Ontario): must be dropped
        {"LOC_GUID": "L3", "PROV_CODE": "48", **blank, "BG_LATITUDE": "45.4", "BG_LONGITUDE": "-75.7"},
    ]
    from pyproj import Transformer
    x, y = Transformer.from_crs(4326, 3347, always_xy=True).transform(-113.4938, 53.5461)
    locs[1]["BG_X"], locs[1]["BG_Y"] = f"{x:.2f}", f"{y:.2f}"
    write_csv(tmp_path / "NAR" / "Locations" / "Location_48.csv", locs)
    addr_blank = {"APT_NO_LABEL": "", "CIVIC_NO_SUFFIX": "", "OFFICIAL_STREET_DIR": "",
                  "MAIL_POSTAL_CODE": ""}
    write_csv(d / "Address_48.csv", [
        {"ADDR_GUID": "A1", "LOC_GUID": "L1", "PROV_CODE": "48", **addr_blank, "CIVIC_NO": "52137",
         "OFFICIAL_STREET_NAME": "222", "OFFICIAL_STREET_TYPE": "RANGE ROAD",
         "CSD_ENG_NAME": "STRATHCONA COUNTY", "MAIL_POSTAL_CODE": "T8B 1A1"},
        {"ADDR_GUID": "A2", "LOC_GUID": "L2", "PROV_CODE": "48", **addr_blank, "CIVIC_NO": "10123",
         "OFFICIAL_STREET_NAME": "99", "OFFICIAL_STREET_TYPE": "ST", "OFFICIAL_STREET_DIR": "NW",
         "CSD_ENG_NAME": "EDMONTON"},
        {"ADDR_GUID": "A3", "LOC_GUID": "L2", "PROV_CODE": "48", **addr_blank, "APT_NO_LABEL": "304",
         "CIVIC_NO": "10123", "OFFICIAL_STREET_NAME": "99", "OFFICIAL_STREET_TYPE": "ST",
         "CSD_ENG_NAME": "EDMONTON"},
        {"ADDR_GUID": "A4", "LOC_GUID": "L3", "PROV_CODE": "48", **addr_blank, "CIVIC_NO": "1",
         "OFFICIAL_STREET_NAME": "MAIN", "OFFICIAL_STREET_TYPE": "ST", "CSD_ENG_NAME": "NOWHERE"},
    ])
    grid = tmp_path / "townships.geojson"
    grid.write_text(json.dumps({"type": "FeatureCollection", "features": [{
        "type": "Feature", "properties": {k: TOWNSHIP[k] for k in ("M", "RGE", "TWP")},
        "geometry": {"type": "Polygon", "coordinates": [TOWNSHIP["ring"]]}}]}))
    return tmp_path


def test_build_and_run(nar, capsys):
    bench = nar / "bench.csv"
    assert load("build_address_benchmark").main(["--nar", str(nar / "NAR"), "--out", str(bench)]) == 0
    rows = list(csv.DictReader(open(bench, encoding="utf-8")))
    kinds = [(r["case_kind"], r["variant"]) for r in rows]
    assert kinds.count(("rural_grid", "clean")) == 1 and len([k for k in kinds if k[0] == "rural_grid"]) == 5
    assert ("lld", "clean") in kinds and ("civic", "clean") in kinds
    assert not any("Main" in r["input"] for r in rows)            # Ontario point dropped
    assert not any("304" in r["input"] for r in rows)             # apartment unit skipped
    rural = {r["variant"]: r["input"] for r in rows if r["case_kind"] == "rural_grid"}
    assert rural["clean"] == "52137 Range Road 222, Strathcona County, AB"
    assert rural["mailing"].startswith("RR 2 Site 5 Box 12, 52137 Range Road 222")
    assert "rge rd" not in rural["lower_typo"] and rural["lower_typo"].islower()
    lld = next(r for r in rows if r["case_kind"] == "lld")
    assert lld["input"] == "NE-10-52-22-W4"
    civ = next(r for r in rows if r["case_kind"] == "civic")
    assert abs(float(civ["true_lat"]) - 53.5461) < 1e-4            # EPSG:3347 converted back

    out = nar / "results"
    assert load("run_address_benchmark").main(
        ["--bench", str(bench), "--grid", str(nar / "townships.geojson"), "--out", str(out),
         "--no-schemes"]) == 0      # the fake township must not get a real county's scheme
    res = {(r["case_kind"], r["variant"]): r for r in csv.DictReader(open(out / "grid.csv"))}
    for var in ("clean", "abbrev", "mailing", "no_town", "lower_typo"):
        r = res[("rural_grid", var)]
        assert r["found"] == "1" and float(r["error_m"]) < 40, (var, r)
    assert res[("lld", "clean")]["found"] == "1"
    assert float(res[("lld", "clean")]["error_m"]) < 600            # within a quarter section
    assert res[("civic", "clean")]["found"] == "0"                   # grid does not do city addresses
    assert "| grid | rural_grid | all |" in (out / "summary.md").read_text()


def test_calibration_writes_places(nar):
    out = nar / "data" / "rural_schemes_ab.csv"
    assert load("calibrate_rural_schemes").main(
        ["--nar", str(nar / "NAR"), "--grid", str(nar / "townships.geojson"),
         "--out", str(out), "--exclude", ""]) == 0
    places = {(r["kind"], r["key"]): r for r in csv.DictReader(open(out.parent / "places_ab.csv"))}
    # every building counted once (the Ontario point is dropped by the loader)
    assert ("postal", "T8B 1A1") not in places          # fewer than 3 buildings: not kept
    assert not any(k == ("csd", "NOWHERE") for k in places)
