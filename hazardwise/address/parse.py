"""Stage 1 of the address resolver: clean the text and work out what kind of address it is.

No network, no data files. Input: whatever the user typed. Output: a ParsedAddress that says
  * what kind of address this is (civic street address, prairie rural grid address, legal land
    description, plain coordinates, postal code only, town only),
  * the pieces (civic number, street, town, province, postal code, rural grid numbers, LLD),
  * a cleaned string for the text geocoders,
  * every change made, so the report can show them.

Canadian address facts this relies on (Canada Post addressing guidelines and Alberta Municipal
Affairs rural addressing standard):
  * "RR 2", "Site 5", "Comp 12", "Box 34", "PO Box", "General Delivery", "C.P." are mailing
    details. They say how mail is delivered, not where the building is, so they are removed.
  * A unit can be written "5-123 Main St", "#5 123 Main St", "Unit 5, 123 Main St".
  * Postal codes are A1A 1A1; the letters D F I O Q U never appear, and W Z never come first.
    The first letter gives the province. A 0 in second place means a rural area.
  * Prairie rural addresses: a 5 or 6 digit number followed by Range Road / Township Road /
    Highway, e.g. "52137 Range Road 222". The number encodes position on the survey grid.
  * Legal land descriptions: [LSD or quarter]-section-township-range-meridian, e.g. NE-16-74-20-W4.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# ------------------------------------------------------------------ provinces and postal codes

PROVINCES = {
    "AB": ["alberta", "alta", "ab"], "BC": ["british columbia", "colombie-britannique", "bc"],
    "SK": ["saskatchewan", "sask", "sk"], "MB": ["manitoba", "man", "mb"],
    "ON": ["ontario", "ont", "on"], "QC": ["quebec", "québec", "que", "qc", "pq"],
    "NB": ["new brunswick", "nouveau-brunswick", "nb"], "NS": ["nova scotia", "nouvelle-écosse", "ns"],
    "PE": ["prince edward island", "île-du-prince-édouard", "pei", "pe"],
    "NL": ["newfoundland and labrador", "newfoundland", "terre-neuve-et-labrador", "nfld", "nl"],
    "YT": ["yukon", "yt"], "NT": ["northwest territories", "territoires du nord-ouest", "nwt", "nt"],
    "NU": ["nunavut", "nu"],
}
POSTAL_FIRST_LETTER = {
    "A": "NL", "B": "NS", "C": "PE", "E": "NB", "G": "QC", "H": "QC", "J": "QC", "K": "ON",
    "L": "ON", "M": "ON", "N": "ON", "P": "ON", "R": "MB", "S": "SK", "T": "AB", "V": "BC",
    "X": "NT", "Y": "YT",   # X is shared by NT and NU
}
_PC_FIRST = "ABCEGHJKLMNPRSTVXY"        # W and Z never come first
_PC_LETTER = "ABCEGHJKLMNPRSTVWXYZ"     # D F I O Q U never appear
POSTAL_RE = re.compile(rf"\b([{_PC_FIRST}]\d[{_PC_LETTER}])\s*-?\s*(\d[{_PC_LETTER}]\d)\b", re.I)

# ------------------------------------------------------------------ street types (Canada Post)

STREET_TYPES = {
    "st": "Street", "str": "Street", "rd": "Road", "ave": "Avenue", "av": "Avenue",
    "dr": "Drive", "drv": "Drive", "cres": "Crescent", "cr": "Crescent", "blvd": "Boulevard",
    "ct": "Court", "crt": "Court", "pl": "Place", "hwy": "Highway", "pkwy": "Parkway",
    "pky": "Parkway", "cir": "Circle", "ln": "Lane", "terr": "Terrace", "tce": "Terrace",
    "sq": "Square", "pt": "Point", "cl": "Close", "gdns": "Gardens", "hts": "Heights",
    "mtn": "Mountain", "cove": "Cove", "trl": "Trail", "lk": "Lake",
}
DIRECTIONS = {"nw", "ne", "sw", "se", "n", "s", "e", "w"}

# ------------------------------------------------------------------ result types


@dataclass
class RuralGrid:
    """A prairie rural address such as '52137 Range Road 222'.

    number:     the 5-6 digit address number as typed, e.g. "52137"
    road_kind:  "range" (runs north-south), "township" (east-west) or "highway"
    road:       the road number, e.g. 222 for Range Road 222 (dashes removed: 22-2 -> 222)
    prefix:     the cross-road number inside the address number, e.g. 521
                (on a range road: the township road to the south; on a township road: the
                range road to the east)
    units:      position past that cross road, e.g. 37
    units_per_mile: numbers per mile along the road (default guess 40; schemes.py replaces it
                with the value fitted for the municipality); None when unknown
    offset_m:   metres between the cross road's line and where numbering starts (fitted per
                municipality, usually 20-55 m; 0 until a scheme is applied)
    scheme:     plain note on which scheme was applied, for the report
    """
    number: str
    road_kind: str
    road: int
    prefix: int
    units: int
    units_per_mile: float | None
    offset_m: float = 0.0
    scheme: str = "default guess (2 unit digits, 40 per mile)"


@dataclass
class LLD:
    """Legal land description. Exactly one of lsd / quarter may be set (or neither)."""
    section: int
    township: int
    range: int
    meridian: int          # 4 for W4, 5 for W5 ...
    quarter: str | None = None   # "NE" | "NW" | "SE" | "SW"
    lsd: int | None = None       # 1..16


@dataclass
class ParsedAddress:
    raw: str
    kind: str                          # civic | rural_grid | lld | coords | postal_only | locality | unknown
    cleaned: str = ""                  # string for text geocoders
    civic_number: str | None = None
    unit: str | None = None
    street: str | None = None
    locality: str | None = None
    province: str | None = None
    postal_code: str | None = None
    rural_postal_area: bool = False    # postal code with 0 in 2nd place (large rural area)
    rural: RuralGrid | None = None
    lld: LLD | None = None
    coords: tuple[float, float] | None = None   # (lat, lon)
    removed: list[str] = field(default_factory=list)   # mailing parts taken out
    changes: list[str] = field(default_factory=list)   # every edit, in plain words
    warnings: list[str] = field(default_factory=list)  # things a human should check


# ------------------------------------------------------------------ helpers


def normalize_postal(text: str) -> tuple[str | None, str]:
    """Find a valid postal code. Returns (code as 'A1A 1A1' or None, text without it)."""
    m = POSTAL_RE.search(text)
    if not m:
        return None, text
    code = f"{m.group(1)} {m.group(2)}".upper()
    return code, (text[:m.start()] + text[m.end():])


def province_from_text(parts: list[str]) -> tuple[str | None, int | None]:
    """Province code from the address parts, checking from the end. Returns (code, index)."""
    for i in range(len(parts) - 1, -1, -1):
        p = re.sub(r"[.\s]+", " ", parts[i].lower()).strip()
        p_compact = p.replace(" ", "")
        for code, names in PROVINCES.items():
            for n in names:
                if p == n or p_compact == n.replace(" ", "") or p.endswith(" " + n):
                    return code, i
    return None, None


COORD_RE = re.compile(
    r"^\s*(-?\d{2}\.\d+)\s*°?\s*([NS])?\s*[,;\s]\s*(-?\d{2,3}\.\d+)\s*°?\s*([EW])?\s*$", re.I)

LLD_RE = re.compile(
    r"\b(?:(?:LSD\s*)?(?P<lsd>\d{1,2})\s*-\s*(?=\d{1,2}\s*-\s*\d{1,3}\s*-\s*\d{1,2}\s*-?\s*W)"
    r"|(?P<q>NE|NW|SE|SW)(?:\s*1/4)?\s*[-\s]\s*)?"
    r"(?:SEC(?:TION)?\s*)?(?P<sec>\d{1,2})\s*[-\s]\s*(?:TWP\s*)?(?P<twp>\d{1,3})\s*[-\s]\s*"
    r"(?:RGE?\s*)?(?P<rge>\d{1,2})\s*[-\s]?\s*W\s*(?P<mer>[1-6])\s*M?\b", re.I)

ROAD_RE = re.compile(
    r"\b(?P<kind>range\s*road|rge\.?\s*rd\.?|range\s*rd\.?|rng\s*rd|r\.?r\.?"
    r"|township\s*road|twp\.?\s*rd\.?|township\s*rd\.?|t\.?r\.?"
    r"|highway|hwy\.?)\s*#?\s*(?P<road>\d{1,3}(?:\s*-\s*\d)?[A-Z]?)\b", re.I)

MAILING_RES = [
    (re.compile(r"\b(?:R\.?R\.?|rural\s+route)\s*#?\s*\d{1,2}\b(?!\s*-\s*\d)", re.I), "rural route"),
    (re.compile(r"\bsite\s*#?\s*\d+\b", re.I), "site"),
    (re.compile(r"\bcomp(?:artment)?\.?\s*#?\s*\d+\b", re.I), "compartment"),
    (re.compile(r"\b(?:P\.?\s*O\.?\s*)?box\s*#?\s*\d+\b", re.I), "box"),
    (re.compile(r"\bC\.?\s*P\.?\s*\d+\b"), "case postale"),
    (re.compile(r"\bgeneral\s+delivery\b", re.I), "general delivery"),
    (re.compile(r"\b(?:STN|station|succ(?:ursale)?)\.?\s+[A-Z][\w-]*\b", re.I), "station"),
    (re.compile(r"\bS/S\s*\d*\b", re.I), "suburban service"),
]


def _road_kind(token: str) -> str:
    t = token.lower().replace(".", "").replace(" ", "")
    if t.startswith(("range", "rge", "rng")) or t == "rr":
        return "range"
    if t.startswith(("township", "twp")) or t == "tr":
        return "township"
    return "highway"


def split_rural_number(number: str) -> tuple[int, int, int | None, list[str]]:
    """'52137' -> prefix 521, units 37, 40 per mile.

    The last 2 digits are the units in the standard (40 units per mile) form. Some counties use
    6-digit numbers with 3 unit digits; we detect that when the 2-digit split would give an
    impossible cross-road number (township roads stop near 1265, range roads near 306).
    """
    notes = []
    p2, u2 = int(number[:-2]), int(number[-2:])
    if len(number) <= 5 or p2 <= 1265:
        return p2, u2, 40, notes
    p3, u3 = int(number[:-3]), int(number[-3:])
    notes.append(f"6-digit rural number {number}: read as cross road {p3}, position {u3}; "
                 "this county's spacing per mile is not known, so the point is less precise")
    return p3, u3, None, notes


# ------------------------------------------------------------------ main entry


def parse(raw: str) -> ParsedAddress:
    text = " ".join(raw.replace("\n", ", ").split())
    out = ParsedAddress(raw=raw, kind="unknown")

    # 0. plain coordinates
    m = COORD_RE.match(text)
    if m:
        lat, lon = float(m.group(1)), float(m.group(3))
        if (m.group(2) or "").upper() == "S":
            lat = -lat
        if (m.group(4) or "").upper() == "W" and lon > 0:
            lon = -lon
        if 41 <= lat <= 84 and -142 <= lon <= -52:
            out.kind, out.coords, out.cleaned = "coords", (lat, lon), f"{lat}, {lon}"
            return out
        out.warnings.append("Looks like coordinates, but they are outside Canada.")

    # 1. postal code
    out.postal_code, text = normalize_postal(text)
    if out.postal_code:
        out.rural_postal_area = out.postal_code[1] == "0"
        out.changes.append(f"postal code {out.postal_code} kept as a check, not sent as text")

    # 2. legal land description (before mailing parts: "RGE" and digits look like other things)
    m = LLD_RE.search(text)
    if m:
        lsd = int(m.group("lsd")) if m.group("lsd") else None
        ld = LLD(section=int(m.group("sec")), township=int(m.group("twp")),
                 range=int(m.group("rge")), meridian=int(m.group("mer")),
                 quarter=(m.group("q") or "").upper() or None, lsd=lsd)
        valid = (1 <= ld.section <= 36 and 1 <= ld.township <= 126 and 1 <= ld.range <= 34
                 and (lsd is None or 1 <= lsd <= 16))
        if valid:
            out.lld = ld
            text = (text[:m.start()] + text[m.end():]).strip(" ,")
        else:
            out.warnings.append(f"'{m.group(0)}' looks like a legal land description but a "
                                "number is out of range; ignored")

    # 3. a 5-6 digit number before Range Road / Township Road / Highway = rural grid address.
    #    Must come before mailing-part removal: "R.R. 222" after a rural number is a range road.
    for road in ROAD_RE.finditer(text):
        before = re.search(r"\b(\d{5,6})\s*,?\s*$", text[:road.start()])
        if not before:
            continue
        num = before.group(1)
        road_no = road.group("road").replace(" ", "").replace("-", "")
        digits = int(re.match(r"\d+", road_no).group(0))
        prefix, units, upm, notes = split_rural_number(num)
        kind = _road_kind(road.group("kind"))
        out.rural = RuralGrid(number=num, road_kind=kind, road=digits, prefix=prefix,
                              units=units, units_per_mile=upm)
        out.warnings += notes
        if upm and units >= upm:
            out.warnings.append(f"position {units} is not possible with {upm} units per mile; "
                                "the number may be mistyped")
        nice = {"range": "Range Road", "township": "Township Road", "highway": "Highway"}[kind]
        out.street = f"{nice} {road_no}"
        out.civic_number = num
        if road.group(0).strip() != out.street:
            out.changes.append(f"'{road.group(0).strip()}' read as '{out.street}'")
        text = (text[:before.start()] + text[road.end():]).strip(" ,")
        break

    # 4. mailing-only parts
    for rx, label in MAILING_RES:
        for mm in list(rx.finditer(text)):
            out.removed.append(mm.group(0).strip())
        text = rx.sub("", text)
    if out.removed:
        out.changes.append("removed mailing details (not a location): " + ", ".join(out.removed))

    # 5. split into comma parts; province; locality
    parts = [p.strip(" .") for p in text.split(",")]
    parts = [p for p in parts if p]
    prov, idx = province_from_text(parts)
    if prov:
        out.province = prov
        last = parts[idx]
        words = last.split()
        # "Calgary AB" in one part: keep the town, drop the province word
        if len(words) > 1 and province_from_text([words[-1]])[0] == prov:
            parts[idx] = " ".join(words[:-1])
        else:
            parts.pop(idx)
    if out.postal_code:
        pc_prov = POSTAL_FIRST_LETTER.get(out.postal_code[0])
        if out.province is None and pc_prov:
            out.province = pc_prov
            out.changes.append(f"province {pc_prov} taken from the postal code")
        elif pc_prov and out.province != pc_prov and not (out.postal_code[0] == "X"
                                                            and out.province in ("NT", "NU")):
            out.warnings.append(f"province {out.province} does not match postal code "
                                f"{out.postal_code} (which is {pc_prov})")

    # 6. civic street address in the first part (if not already a rural grid address)
    if not out.rural and parts:
        first = parts[0]
        cm = re.match(r"^(?:(?:unit|suite|apt|app)\.?\s*(?P<u1>\w+)\s+|#\s*(?P<u2>\w+)\s+"
                      r"|(?P<u3>\w+)\s*-\s*(?=\d))?(?P<num>\d+[A-Z]?(?:\s*1/2)?)\s+(?P<street>.+)$",
                      first, re.I)
        if cm:
            out.unit = cm.group("u1") or cm.group("u2") or cm.group("u3")
            out.civic_number = cm.group("num").upper()
            out.street = expand_street(cm.group("street"), out.changes)
            parts = parts[1:]
        elif re.search(r"[A-Za-z]", first) and len(parts) > 1 and ROAD_RE.search(first):
            out.street = expand_street(first, out.changes)
            parts = parts[1:]
        if out.unit:
            out.changes.append(f"unit {out.unit} set aside (same building location)")
    if parts:
        loc = parts[-1]
        out.locality = loc.title() if loc.islower() or loc.isupper() else loc
        if len(parts) > 1 and not out.street:
            out.street = expand_street(parts[0], out.changes)

    # 7. kind and cleaned text
    if out.lld:
        out.kind = "lld"
    elif out.rural:
        out.kind = "rural_grid"
    elif out.street and out.civic_number:
        out.kind = "civic"
    elif out.street or out.locality:
        out.kind = "locality" if not out.street else "street"
    elif out.postal_code:
        out.kind = "postal_only"
    pieces = [" ".join(x for x in (out.civic_number, out.street) if x), out.locality, out.province]
    out.cleaned = ", ".join(p for p in pieces if p)
    if out.kind == "postal_only":
        out.cleaned = out.postal_code
    return out


def expand_street(street: str, changes: list[str] | None = None) -> str:
    """'macleod trl sw' -> 'Macleod Trail SW'; 'ave' -> 'Avenue'. Only whole words change."""
    words, out = street.split(), []
    for i, w in enumerate(words):
        key = w.lower().strip(".")
        if key in DIRECTIONS:
            out.append(key.upper())
        elif key in STREET_TYPES and i > 0:
            out.append(STREET_TYPES[key])
        elif w.isupper() or w.islower():
            out.append(w.capitalize() if not w[0].isdigit() else w.lower())
        else:
            out.append(w)
    new = " ".join(out)
    if changes is not None and new.lower() != street.lower():
        changes.append(f"'{street}' written as '{new}'")
    return new
