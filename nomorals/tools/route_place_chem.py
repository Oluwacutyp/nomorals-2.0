"""Routing/places depth + chemistry/constants: the atlas-lab department.

Main already had an internal maps geocode federation
(``nomorals.maps``: local gazetteer, then Nominatim/Overpass) but no
Devon tool or HTTP surface for routing, places, or reverse depth,
and no chemistry at all: no periodic table, no compound lookup, no
molar mass, no physical constants, no unit conversion organ. This
organ is that department, composed from keyless public rungs plus
local tables, provenance on every row, rung-down named, never
invented:

- ``status`` / ``sources`` — rung vocabulary, caps, no network.
- ``geocode`` — Nominatim search: display name, coordinates, type,
  importance, bounding box, structured address.
- ``reverse`` — Nominatim reverse at a zoom, structured address.
- ``places`` — Overpass around-search over a closed category
  vocabulary (cafe, pharmacy, fuel, ...), distance-sorted, OSM ids
  and tags carried; zero results is a named empty, not an error.
- ``route`` — OSRM/FOSSGIS car/foot/bike routing between 2..8
  points (coordinates or place names geocoded first): distance,
  duration, legs, turn steps with road names, waypoint snap
  distance. Demo-server limits named in provenance.
- ``matrix`` — duration/distance table from up to 8 origins to up
  to 8 destinations; unreachable pairs are null, named.
- ``nearest`` — snap a point to the nearest routable road segment.
- ``element`` — local periodic table: all 118 elements by symbol,
  name, or atomic number, with standard atomic weight, group,
  period, category, electron configuration (Aufbau, exceptions
  named).
- ``compound`` — PubChem PUG REST by name, CID, or SMILES:
  formula, molecular weight, IUPAC name, SMILES, XLogP, H-bond
  counts, synonyms (capped).
- ``formula`` — PubChem fastformula search: compounds matching a
  molecular formula, capped.
- ``molar_mass`` — local formula parser (nested parentheses,
  hydrates with ``.``/``·``) over the periodic table: exact
  composition, mass fractions, total g/mol. Unknown symbols and
  malformed formulas refused named.
- ``constants`` — CODATA/SI physical constants; SI-defining exact
  values flagged exact, measured values carry uncertainty.
- ``convert`` — local unit conversion: length, mass, temperature,
  pressure, energy, speed, area, volume, time. Cross-dimension
  refused named.
- ``brief`` — composition: geocode a place, nearest road, nearby
  places, and (with a destination) a route; failed rungs named.
- ``ask`` — plain words: "route from Lagos to Ibadan",
  "pharmacies near 6.52, 3.38", "where is Lekki Phase 1",
  "element iron", "compound caffeine", "molar mass of H2SO4",
  "constant speed of light", "convert 5 miles to km".

Caps refuse named, never clamp. Network rungs are allowlist-host
only, size-capped, timed out, and injectable for tests. Nominatim
and Overpass are community services: one request per action, no
bulk, attribution carried in every row.
"""

from __future__ import annotations

import json
import math
import re
import time
import urllib.parse
import urllib.request
from typing import Any, Callable

__all__ = ["route_place_chem", "parse_ask", "register", "ACTIONS",
           "parse_formula", "molar_mass_of", "ELEMENTS", "CONSTANTS"]

ACTIONS = ("status", "sources", "geocode", "reverse", "places",
           "route", "matrix", "nearest", "element", "compound",
           "formula", "molar_mass", "constants", "convert",
           "brief", "ask")
MAX_LIMIT = 25
MAX_QUERY = 200
MAX_POINTS = 8
MAX_RADIUS_M = 20000
MAX_TOTAL_ATOMS = 1_000_000
ALLOWED_HOSTS = frozenset({
    "nominatim.openstreetmap.org",
    "overpass-api.de",
    "router.project-osrm.org",
    "routing.openstreetmap.de",
    "pubchem.ncbi.nlm.nih.gov",
})
_SOURCES = {
    "geocode": "Nominatim / OpenStreetMap (ODbL, keyless)",
    "reverse": "Nominatim / OpenStreetMap (ODbL, keyless)",
    "places": "Overpass API / OpenStreetMap (ODbL, keyless)",
    "route": "OSRM routing (FOSSGIS demo servers, OSM data)",
    "matrix": "OSRM table (FOSSGIS demo servers, OSM data)",
    "nearest": "OSRM nearest (FOSSGIS demo servers, OSM data)",
    "element": "local periodic table (standard atomic weights)",
    "compound": "PubChem PUG REST (keyless)",
    "formula": "PubChem PUG REST fastformula (keyless)",
    "molar_mass": "local formula parser over periodic table",
    "constants": "local CODATA/SI constants table",
    "convert": "local unit conversion (SI definitions)",
    "brief": "local composition over geocode/nearest/places/route",
}
_PROFILES = {"car": "routed-car", "driving": "routed-car",
             "foot": "routed-foot", "walking": "routed-foot",
             "bike": "routed-bike", "cycling": "routed-bike"}
# Closed places vocabulary -> OSM tag filter. Anything outside is
# refused named with the vocabulary, never passed raw to Overpass.
_PLACE_CATEGORIES = {
    "cafe": '["amenity"="cafe"]',
    "restaurant": '["amenity"="restaurant"]',
    "fast_food": '["amenity"="fast_food"]',
    "bar": '["amenity"="bar"]',
    "pharmacy": '["amenity"="pharmacy"]',
    "hospital": '["amenity"="hospital"]',
    "clinic": '["amenity"="clinic"]',
    "fuel": '["amenity"="fuel"]',
    "atm": '["amenity"="atm"]',
    "bank": '["amenity"="bank"]',
    "school": '["amenity"="school"]',
    "university": '["amenity"="university"]',
    "police": '["amenity"="police"]',
    "fire_station": '["amenity"="fire_station"]',
    "parking": '["amenity"="parking"]',
    "bus_station": '["amenity"="bus_station"]',
    "marketplace": '["amenity"="marketplace"]',
    "place_of_worship": '["amenity"="place_of_worship"]',
    "hotel": '["tourism"="hotel"]',
    "museum": '["tourism"="museum"]',
    "park": '["leisure"="park"]',
    "supermarket": '["shop"="supermarket"]',
    "bakery": '["shop"="bakery"]',
    "charging_station": '["amenity"="charging_station"]',
}


def _bad(msg: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": "bad_input", "error": msg}


def _rung(msg: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": "rung_failed", "error": msg}


def _describe(value: Any) -> str:
    """Short, safe rendering for error messages (huge ints and
    long strings must not blow up the refusal itself)."""
    if isinstance(value, int) and not isinstance(value, bool) \
            and value.bit_length() > 128:
        return f"int with {value.bit_length()} bits"
    text = repr(value)
    return text if len(text) <= 80 else text[:77] + "..."


def _is_num(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:  # huge int
        return False


def _num(name: str, value: Any, lo: float, hi: float) -> float | dict:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return _bad(f"{name} must be a number, got {_describe(value)}")
    try:
        value = float(value)
    except OverflowError:
        return _bad(f"{name} must be finite {lo}..{hi}; "
                    "huge integer refused")
    if not math.isfinite(value) or not lo <= value <= hi:
        return _bad(f"{name} must be {lo}..{hi}, got {value}")
    return value


def _int(name: str, value: Any, lo: int, hi: int) -> int | dict:
    if isinstance(value, bool) or not isinstance(value, int):
        return _bad(f"{name} must be an integer, got {_describe(value)}")
    if not lo <= value <= hi:
        return _bad(f"{name} must be {lo}..{hi}, "
                    f"got {_describe(value)}")
    return value


# ── rung response validation ─────────────────────────────────────
# Every network rung validates finite/range/shape before dressing a
# result ok: a NaN/Infinity/out-of-range/string-typed field from a
# rung is a named rung failure, never passed through (strict JSON
# must always hold on output).
def _rung_number(rung: str, field: str, value: Any,
                 lo: float | None = None, hi: float | None = None,
                 allow_str: bool = False,
                 positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(
            value, (int, float, str) if allow_str else (int, float)):
        raise ValueError(
            f"{rung} rung shape: {field} must be a finite number, "
            f"got {_describe(value)}")
    try:
        num = float(value)
    except (ValueError, OverflowError):
        raise ValueError(
            f"{rung} rung shape: {field} must be a finite number, "
            f"got {_describe(value)}") from None
    if not math.isfinite(num) or (positive and num <= 0) or \
            (lo is not None and num < lo) or \
            (hi is not None and num > hi):
        if positive:
            bounds = "positive finite"
        elif lo is not None and hi is not None:
            bounds = f"finite {lo}..{hi}"
        elif lo is not None:
            bounds = f"finite >= {lo}"
        elif hi is not None:
            bounds = f"finite <= {hi}"
        else:
            bounds = "finite"
        raise ValueError(
            f"{rung} rung shape: {field} must be {bounds}, "
            f"got {_describe(value)}")
    return num


def _rung_coord(rung: str, field: str, value: Any, lo: float,
                hi: float, allow_str: bool = True) -> float:
    return _rung_number(rung, field, value, lo, hi,
                        allow_str=allow_str)


def _location_pair(rung: str, value: Any) -> tuple[float, float]:
    """OSRM [longitude, latitude] -> (lat, lon), shape-checked."""
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError(
            f"{rung} rung shape: location must be "
            f"[longitude, latitude], got {_describe(value)}")
    lon = _rung_coord(rung, "location longitude", value[0],
                      -180.0, 180.0, allow_str=False)
    lat = _rung_coord(rung, "location latitude", value[1],
                      -90.0, 90.0, allow_str=False)
    return (lat, lon)


def _opt_str(rung: str, field: str, value: Any) -> str | None:
    if value is not None and not isinstance(value, str):
        raise ValueError(
            f"{rung} rung shape: {field} must be a string, "
            f"got {_describe(value)}")
    return value


def _opt_id(rung: str, field: str, value: Any) -> int | None:
    if value is not None and (isinstance(value, bool) or
                              not isinstance(value, int) or
                              value <= 0):
        raise ValueError(
            f"{rung} rung shape: {field} must be a positive "
            f"integer, got {_describe(value)}")
    return value


def _check_json_finite(rung: str, field: str, value: Any,
                       depth: int = 0) -> None:
    """Passthrough structures (address/tags) must stay strict-JSON:
    no NaN/Infinity nested anywhere, no exotic types."""
    if depth > 20:
        raise ValueError(f"{rung} rung shape: {field} nested too deep")
    if value is None or isinstance(value, (str, bool)):
        return
    if isinstance(value, int):
        if value.bit_length() > 1024:
            raise ValueError(
                f"{rung} rung shape: {field} integer too large")
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(
                f"{rung} rung shape: {field} must be finite, "
                f"got {value}")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError(
                    f"{rung} rung shape: {field} keys must be strings")
            _check_json_finite(rung, field, item, depth + 1)
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            _check_json_finite(rung, field, item, depth + 1)
        return
    raise ValueError(
        f"{rung} rung shape: {field} has unsupported type "
        f"{type(value).__name__}")


def _point(lat: Any, lon: Any) -> tuple | dict:
    if lat is None or lon is None:
        return _bad("latitude and longitude are required together")
    la = _num("latitude", lat, -90.0, 90.0)
    if isinstance(la, dict):
        return la
    lo = _num("longitude", lon, -180.0, 180.0)
    if isinstance(lo, dict):
        return lo
    return (la, lo)


def _query_text(name: str, value: Any) -> str | dict:
    if not isinstance(value, str) or not value.strip():
        return _bad(f"{name} must be a non-empty string")
    if len(value.strip()) > MAX_QUERY:
        return _bad(f"{name} must be <= {MAX_QUERY} chars")
    return value.strip()


def _fetch_json(url: str, timeout_s: int = 25,
                post_data: bytes | None = None) -> Any:
    host = urllib.parse.urlparse(url).hostname or ""
    if host not in ALLOWED_HOSTS:
        raise ValueError(f"host {host!r} is not an atlas-lab rung")
    req = urllib.request.Request(
        url, data=post_data,
        headers={"User-Agent": "nomorals-route-place-chem/1"})
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        final_host = urllib.parse.urlparse(resp.geturl()).hostname or ""
        if final_host not in ALLOWED_HOSTS:
            raise ValueError(f"redirect to non-rung host {final_host!r}")
        raw = resp.read(1_000_001)
    if len(raw) > 1_000_000:
        raise ValueError("rung response exceeded 1MB cap")
    return json.loads(raw.decode("utf-8"))


def _prov(action: str, now: float, **extra: Any) -> dict[str, Any]:
    return {"organ": "route_place_chem", "action": action,
            "source": _SOURCES[action], "retrieved_at": now, **extra}


def _haversine_m(a: tuple, b: tuple) -> float:
    r = 6371008.8
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp = math.radians(b[0] - a[0])
    dl = math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) \
        * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


# ── periodic table ───────────────────────────────────────────────
# symbol name atomic_weight category group period; weight in
# brackets in the source data = mass number of longest-lived
# isotope for elements with no standard atomic weight.
_ELEMENT_ROWS = """
H hydrogen 1.008 nonmetal 1 1
He helium 4.0026 noble_gas 18 1
Li lithium 6.94 alkali_metal 1 2
Be beryllium 9.0122 alkaline_earth 2 2
B boron 10.81 metalloid 13 2
C carbon 12.011 nonmetal 14 2
N nitrogen 14.007 nonmetal 15 2
O oxygen 15.999 nonmetal 16 2
F fluorine 18.998 halogen 17 2
Ne neon 20.180 noble_gas 18 2
Na sodium 22.990 alkali_metal 1 3
Mg magnesium 24.305 alkaline_earth 2 3
Al aluminium 26.982 post_transition 13 3
Si silicon 28.085 metalloid 14 3
P phosphorus 30.974 nonmetal 15 3
S sulfur 32.06 nonmetal 16 3
Cl chlorine 35.45 halogen 17 3
Ar argon 39.948 noble_gas 18 3
K potassium 39.098 alkali_metal 1 4
Ca calcium 40.078 alkaline_earth 2 4
Sc scandium 44.956 transition_metal 3 4
Ti titanium 47.867 transition_metal 4 4
V vanadium 50.942 transition_metal 5 4
Cr chromium 51.996 transition_metal 6 4
Mn manganese 54.938 transition_metal 7 4
Fe iron 55.845 transition_metal 8 4
Co cobalt 58.933 transition_metal 9 4
Ni nickel 58.693 transition_metal 10 4
Cu copper 63.546 transition_metal 11 4
Zn zinc 65.38 transition_metal 12 4
Ga gallium 69.723 post_transition 13 4
Ge germanium 72.630 metalloid 14 4
As arsenic 74.922 metalloid 15 4
Se selenium 78.971 nonmetal 16 4
Br bromine 79.904 halogen 17 4
Kr krypton 83.798 noble_gas 18 4
Rb rubidium 85.468 alkali_metal 1 5
Sr strontium 87.62 alkaline_earth 2 5
Y yttrium 88.906 transition_metal 3 5
Zr zirconium 91.224 transition_metal 4 5
Nb niobium 92.906 transition_metal 5 5
Mo molybdenum 95.95 transition_metal 6 5
Tc technetium 98 transition_metal 7 5
Ru ruthenium 101.07 transition_metal 8 5
Rh rhodium 102.91 transition_metal 9 5
Pd palladium 106.42 transition_metal 10 5
Ag silver 107.87 transition_metal 11 5
Cd cadmium 112.41 transition_metal 12 5
In indium 114.82 post_transition 13 5
Sn tin 118.71 post_transition 14 5
Sb antimony 121.76 metalloid 15 5
Te tellurium 127.60 metalloid 16 5
I iodine 126.90 halogen 17 5
Xe xenon 131.29 noble_gas 18 5
Cs caesium 132.91 alkali_metal 1 6
Ba barium 137.33 alkaline_earth 2 6
La lanthanum 138.91 lanthanide 3 6
Ce cerium 140.12 lanthanide 3 6
Pr praseodymium 140.91 lanthanide 3 6
Nd neodymium 144.24 lanthanide 3 6
Pm promethium 145 lanthanide 3 6
Sm samarium 150.36 lanthanide 3 6
Eu europium 151.96 lanthanide 3 6
Gd gadolinium 157.25 lanthanide 3 6
Tb terbium 158.93 lanthanide 3 6
Dy dysprosium 162.50 lanthanide 3 6
Ho holmium 164.93 lanthanide 3 6
Er erbium 167.26 lanthanide 3 6
Tm thulium 168.93 lanthanide 3 6
Yb ytterbium 173.05 lanthanide 3 6
Lu lutetium 174.97 lanthanide 3 6
Hf hafnium 178.49 transition_metal 4 6
Ta tantalum 180.95 transition_metal 5 6
W tungsten 183.84 transition_metal 6 6
Re rhenium 186.21 transition_metal 7 6
Os osmium 190.23 transition_metal 8 6
Ir iridium 192.22 transition_metal 9 6
Pt platinum 195.08 transition_metal 10 6
Au gold 196.97 transition_metal 11 6
Hg mercury 200.59 transition_metal 12 6
Tl thallium 204.38 post_transition 13 6
Pb lead 207.2 post_transition 14 6
Bi bismuth 208.98 post_transition 15 6
Po polonium 209 post_transition 16 6
At astatine 210 halogen 17 6
Rn radon 222 noble_gas 18 6
Fr francium 223 alkali_metal 1 7
Ra radium 226 alkaline_earth 2 7
Ac actinium 227 actinide 3 7
Th thorium 232.04 actinide 3 7
Pa protactinium 231.04 actinide 3 7
U uranium 238.03 actinide 3 7
Np neptunium 237 actinide 3 7
Pu plutonium 244 actinide 3 7
Am americium 243 actinide 3 7
Cm curium 247 actinide 3 7
Bk berkelium 247 actinide 3 7
Cf californium 251 actinide 3 7
Es einsteinium 252 actinide 3 7
Fm fermium 257 actinide 3 7
Md mendelevium 258 actinide 3 7
No nobelium 259 actinide 3 7
Lr lawrencium 266 actinide 3 7
Rf rutherfordium 267 transition_metal 4 7
Db dubnium 268 transition_metal 5 7
Sg seaborgium 269 transition_metal 6 7
Bh bohrium 270 transition_metal 7 7
Hs hassium 277 transition_metal 8 7
Mt meitnerium 278 unknown 9 7
Ds darmstadtium 281 unknown 10 7
Rg roentgenium 282 unknown 11 7
Cn copernicium 285 unknown 12 7
Nh nihonium 286 unknown 13 7
Fl flerovium 289 unknown 14 7
Mc moscovium 290 unknown 15 7
Lv livermorium 293 unknown 16 7
Ts tennessine 294 unknown 17 7
Og oganesson 294 unknown 18 7
"""
ELEMENTS: dict[str, dict[str, Any]] = {}
for _z, _line in enumerate(_ELEMENT_ROWS.strip().splitlines(), 1):
    _sym, _name, _w, _cat, _g, _p = _line.split()
    ELEMENTS[_sym] = {
        "atomic_number": _z, "symbol": _sym, "name": _name,
        "atomic_weight": float(_w), "category": _cat,
        "group": int(_g), "period": int(_p)}
_ELEMENT_BY_NAME = {e["name"]: e for e in ELEMENTS.values()}
_ELEMENT_BY_NAME.update({"aluminum": ELEMENTS["Al"],
                         "cesium": ELEMENTS["Cs"],
                         "sulphur": ELEMENTS["S"]})
# Aufbau exceptions where the simple filling order is wrong.
_CONFIG_EXCEPTIONS = {"Cr", "Cu", "Nb", "Mo", "Ru", "Rh", "Pd",
                      "Ag", "Pt", "Au", "La", "Ce", "Gd", "Ac",
                      "Th", "Pa", "U", "Np", "Cm", "Lr"}
_ORBITALS = [(1, "s", 2), (2, "s", 2), (2, "p", 6), (3, "s", 2),
             (3, "p", 6), (4, "s", 2), (3, "d", 10), (4, "p", 6),
             (5, "s", 2), (4, "d", 10), (5, "p", 6), (6, "s", 2),
             (4, "f", 14), (5, "d", 10), (6, "p", 6), (7, "s", 2),
             (5, "f", 14), (6, "d", 10), (7, "p", 6)]


def _electron_config(z: int) -> str:
    parts, left = [], z
    for n, sub, cap in _ORBITALS:
        if left <= 0:
            break
        take = min(cap, left)
        parts.append(f"{n}{sub}{take}")
        left -= take
    return " ".join(parts)


def parse_formula(formula: str) -> dict[str, int] | dict:
    """Parse a molecular formula into element counts.

    Supports nested parentheses/brackets and hydrate segments
    separated by '.' or '·' with a leading coefficient, e.g.
    Ca(OH)2, CuSO4·5H2O. Unknown symbols and malformed input are
    refused named, never guessed."""
    if not isinstance(formula, str) or not formula.strip():
        return _bad("formula must be a non-empty string")
    # Cap on the raw input: space-padding must not bypass it.
    if len(formula) > 200:
        return _bad("formula must be <= 200 chars")
    text = formula.strip().replace("·", ".").replace(" ", "")
    total: dict[str, int] = {}
    for segment in text.split("."):
        if not segment:
            return _bad(f"empty hydrate segment in {formula!r}")
        coeff = 1
        m = re.match(r"^(\d+)", segment)
        if m and len(segment) > len(m.group(1)):
            coeff = int(m.group(1))
            segment = segment[len(m.group(1)):]
            if coeff <= 0 or coeff > 1000:
                return _bad("hydrate coefficient must be 1..1000")
        # Stack entries carry their opening bracket so a mismatched
        # closer (H2], Ca(OH]2) is refused, not silently paired.
        stack: list[tuple[str | None, dict[str, int]]] = [(None, {})]
        i = 0
        while i < len(segment):
            ch = segment[i]
            if ch in "([{":
                stack.append((ch, {}))
                i += 1
            elif ch in ")]}":
                if len(stack) < 2:
                    return _bad(f"unbalanced {ch!r} in {formula!r}")
                opener, group = stack[-1]
                if {"(": ")", "[": "]", "{": "}"}[opener] != ch:
                    return _bad(
                        f"bracket type mismatch {opener!r} closed "
                        f"by {ch!r} in {formula!r}")
                stack.pop()
                if not group:
                    return _bad(f"empty group in {formula!r}")
                i += 1
                m = re.match(r"\d+", segment[i:])
                mult = int(m.group(0)) if m else 1
                if m:
                    i += len(m.group(0))
                if mult <= 0 or mult > 10000:
                    return _bad("group multiplier must be 1..10000")
                for sym, n in group.items():
                    if n * mult > MAX_TOTAL_ATOMS:
                        return _bad(
                            "formula total atom count exceeds cap "
                            f"{MAX_TOTAL_ATOMS}")
                    stack[-1][1][sym] = stack[-1][1].get(sym, 0) + n * mult
                if sum(stack[-1][1].values()) > MAX_TOTAL_ATOMS:
                    return _bad(
                        "formula total atom count exceeds cap "
                        f"{MAX_TOTAL_ATOMS}")
            elif ch.isupper():
                sym = ch
                if i + 1 < len(segment) and segment[i + 1].islower():
                    sym += segment[i + 1]
                    i += 1
                if sym not in ELEMENTS:
                    return _bad(f"unknown element symbol {sym!r}")
                i += 1
                m = re.match(r"\d+", segment[i:])
                n = int(m.group(0)) if m else 1
                if m:
                    i += len(m.group(0))
                if n <= 0 or n > 10000:
                    return _bad("atom count must be 1..10000")
                stack[-1][1][sym] = stack[-1][1].get(sym, 0) + n
            else:
                return _bad(f"unexpected character {ch!r} in "
                            f"formula {formula!r}")
        if len(stack) != 1:
            return _bad(f"unbalanced brackets in {formula!r}")
        for sym, n in stack[0][1].items():
            if n * coeff > MAX_TOTAL_ATOMS:
                return _bad(
                    "formula total atom count exceeds cap "
                    f"{MAX_TOTAL_ATOMS}")
            total[sym] = total.get(sym, 0) + n * coeff
        if sum(total.values()) > MAX_TOTAL_ATOMS:
            return _bad(
                "formula total atom count exceeds cap "
                f"{MAX_TOTAL_ATOMS}")
    if not total:
        return _bad(f"no elements parsed from {formula!r}")
    return total


def molar_mass_of(formula: str) -> dict[str, Any]:
    comp = parse_formula(formula)
    if "ok" in comp:
        return comp
    rows, total = [], 0.0
    for sym in sorted(comp, key=lambda s: ELEMENTS[s]["atomic_number"]):
        e = ELEMENTS[sym]
        mass = e["atomic_weight"] * comp[sym]
        total += mass
        rows.append({"symbol": sym, "name": e["name"],
                     "count": comp[sym],
                     "atomic_weight": e["atomic_weight"],
                     "mass_contribution": round(mass, 6)})
    if not math.isfinite(total):
        return _bad("molar mass result is not finite; refused")
    for row in rows:
        row["mass_fraction"] = round(
            row["mass_contribution"] / total, 6) if total else None
    return {"composition": rows, "molar_mass_g_per_mol": round(total, 6),
            "total_atoms": sum(comp.values())}


# ── physical constants (CODATA 2022 / SI) ────────────────────────
CONSTANTS: dict[str, dict[str, Any]] = {
    "speed_of_light": {"value": 299792458, "unit": "m/s",
                       "exact": True, "symbol": "c"},
    "planck": {"value": 6.62607015e-34, "unit": "J/Hz",
               "exact": True, "symbol": "h"},
    "elementary_charge": {"value": 1.602176634e-19, "unit": "C",
                          "exact": True, "symbol": "e"},
    "boltzmann": {"value": 1.380649e-23, "unit": "J/K",
                  "exact": True, "symbol": "kB"},
    "avogadro": {"value": 6.02214076e23, "unit": "1/mol",
                 "exact": True, "symbol": "NA"},
    "gas_constant": {"value": 8.31446261815324, "unit": "J/(mol K)",
                     "exact": True, "symbol": "R",
                     "note": "NA*kB, exact by SI definitions"},
    "gravitational": {"value": 6.67430e-11,
                      "unit": "m^3/(kg s^2)", "exact": False,
                      "uncertainty": 0.00015e-11, "symbol": "G"},
    "electron_mass": {"value": 9.109383713e-31, "unit": "kg",
                      "exact": False, "uncertainty": 0.000000028e-31,
                      "symbol": "me"},
    "proton_mass": {"value": 1.67262192595e-27, "unit": "kg",
                    "exact": False,
                    "uncertainty": 0.00000000052e-27, "symbol": "mp"},
    "fine_structure": {"value": 7.2973525643e-3, "unit": "1",
                       "exact": False, "uncertainty": 0.0000000011e-3,
                       "symbol": "alpha"},
    "standard_gravity": {"value": 9.80665, "unit": "m/s^2",
                         "exact": True, "symbol": "g0",
                         "note": "conventional exact value"},
    "astronomical_unit": {"value": 149597870700, "unit": "m",
                          "exact": True, "symbol": "au"},
    "electron_volt": {"value": 1.602176634e-19, "unit": "J",
                      "exact": True, "symbol": "eV"},
    "faraday": {"value": 96485.3321233100184, "unit": "C/mol",
                "exact": True, "symbol": "F",
                "note": "NA*e, exact by SI definitions"},
}
_CONSTANT_ALIASES = {"c": "speed_of_light", "h": "planck",
                     "kb": "boltzmann", "na": "avogadro",
                     "g": "gravitational", "r": "gas_constant",
                     "alpha": "fine_structure", "au": "astronomical_unit"}

# ── unit conversion ──────────────────────────────────────────────
# dimension -> unit -> factor to SI base (temperature special-cased)
_UNITS: dict[str, dict[str, float]] = {
    "length": {"m": 1, "km": 1000, "cm": 0.01, "mm": 0.001,
               "mile": 1609.344, "yard": 0.9144, "foot": 0.3048,
               "inch": 0.0254, "nautical_mile": 1852,
               "light_year": 9460730472580800},
    "mass": {"kg": 1, "g": 0.001, "mg": 1e-6, "tonne": 1000,
             "pound": 0.45359237, "ounce": 0.028349523125},
    "pressure": {"pa": 1, "kpa": 1000, "bar": 100000,
                 "atm": 101325, "psi": 6894.757293168,
                 "mmhg": 133.322387415},
    "energy": {"j": 1, "kj": 1000, "cal": 4.184, "kcal": 4184,
               "kwh": 3600000, "ev": 1.602176634e-19,
               "btu": 1055.05585262},
    "speed": {"m/s": 1, "km/h": 1000 / 3600, "mph": 0.44704,
              "knot": 1852 / 3600},
    "area": {"m2": 1, "km2": 1e6, "hectare": 10000,
             "acre": 4046.8564224, "ft2": 0.09290304},
    "volume": {"m3": 1, "litre": 0.001, "ml": 1e-6,
               "gallon_us": 0.003785411784, "ft3": 0.028316846592},
    "time": {"s": 1, "min": 60, "hour": 3600, "day": 86400,
             "week": 604800},
}
_UNIT_ALIASES = {"miles": "mile", "mi": "mile", "kmh": "km/h",
                 "kph": "km/h", "lbs": "pound", "lb": "pound",
                 "oz": "ounce", "l": "litre", "liter": "litre",
                 "liters": "litre", "litres": "litre",
                 "feet": "foot", "ft": "foot", "inches": "inch",
                 "in": "inch", "yards": "yard", "yd": "yard",
                 "hours": "hour", "hr": "hour", "mins": "min",
                 "minutes": "min", "seconds": "s", "sec": "s",
                 "days": "day", "weeks": "week", "grams": "g",
                 "kilograms": "kg", "tonnes": "tonne",
                 "knots": "knot", "acres": "acre",
                 "hectares": "hectare", "gallons": "gallon_us",
                 "celsius": "c", "fahrenheit": "f", "kelvin": "k"}


def _convert(value: Any, from_unit: str, to_unit: str) -> dict:
    if not isinstance(from_unit, str) or \
            not isinstance(to_unit, str):
        return _bad("from_unit and to_unit must be strings, got "
                    f"{type(from_unit).__name__} and "
                    f"{type(to_unit).__name__}")
    v = _num("value", value, -1e308, 1e308)
    if isinstance(v, dict):
        return v
    fu = _UNIT_ALIASES.get(from_unit.strip().lower(),
                           from_unit.strip().lower())
    tu = _UNIT_ALIASES.get(to_unit.strip().lower(),
                           to_unit.strip().lower())
    if fu in ("c", "f", "k") or tu in ("c", "f", "k"):
        if fu not in ("c", "f", "k") or tu not in ("c", "f", "k"):
            return _bad(f"cannot convert {from_unit!r} to "
                        f"{to_unit!r}: temperature vs other dimension")
        kelvin = {"c": v + 273.15, "f": (v + 459.67) * 5 / 9,
                  "k": v}[fu]
        if not math.isfinite(kelvin):
            return _bad("conversion result is not finite; refused")
        if kelvin < 0:
            return _bad("temperature below absolute zero")
        out = {"c": kelvin - 273.15, "f": kelvin * 9 / 5 - 459.67,
               "k": kelvin}[tu]
        if not math.isfinite(out):
            return _bad("conversion result is not finite; refused")
        return {"value": v, "from_unit": fu, "to_unit": tu,
                "result": out, "dimension": "temperature"}
    fdim = next((d for d, us in _UNITS.items() if fu in us), None)
    tdim = next((d for d, us in _UNITS.items() if tu in us), None)
    if fdim is None:
        return _bad(f"unknown unit {from_unit!r}; known dimensions: "
                    + ", ".join(sorted(_UNITS)) + ", temperature")
    if tdim is None:
        return _bad(f"unknown unit {to_unit!r}")
    if fdim != tdim:
        return _bad(f"cannot convert {fdim} ({fu}) to {tdim} ({tu})")
    result = v * _UNITS[fdim][fu] / _UNITS[fdim][tu]
    if not math.isfinite(result):
        return _bad("conversion result is not finite; refused")
    return {"value": v, "from_unit": fu, "to_unit": tu,
            "result": result, "dimension": fdim}


# ── network rungs ────────────────────────────────────────────────
def _geocode(query: str, limit: int, fetch: Callable,
             now: float) -> dict:
    qs = urllib.parse.urlencode({
        "q": query, "format": "jsonv2", "limit": limit,
        "addressdetails": 1})
    data = fetch(f"https://nominatim.openstreetmap.org/search?{qs}")
    if not isinstance(data, list):
        raise ValueError("geocode rung shape: response must be a list")
    rows = []
    for item in data[:limit]:
        if not isinstance(item, dict):
            raise ValueError(
                "geocode rung shape: each result must be an object")
        display = item.get("display_name")
        if not isinstance(display, str) or not display.strip():
            raise ValueError(
                "geocode rung shape: display_name must be a "
                "non-empty string")
        importance = item.get("importance")
        if importance is not None:
            importance = _rung_number(
                "geocode", "importance", importance, 0.0, 1.0)
        bbox = item.get("boundingbox")
        if bbox is not None:
            if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
                raise ValueError(
                    "geocode rung shape: boundingbox must be "
                    "[min_lat, max_lat, min_lon, max_lon]")
            bbox = [
                _rung_coord("geocode", "boundingbox latitude",
                            bbox[0], -90.0, 90.0),
                _rung_coord("geocode", "boundingbox latitude",
                            bbox[1], -90.0, 90.0),
                _rung_coord("geocode", "boundingbox longitude",
                            bbox[2], -180.0, 180.0),
                _rung_coord("geocode", "boundingbox longitude",
                            bbox[3], -180.0, 180.0)]
            if bbox[0] > bbox[1] or bbox[2] > bbox[3]:
                raise ValueError(
                    "geocode rung shape: boundingbox min exceeds max")
        address = item.get("address")
        if address is None:
            address = {}
        if not isinstance(address, dict):
            raise ValueError(
                "geocode rung shape: address must be an object")
        _check_json_finite("geocode", "address", address)
        rows.append({
            "display_name": display,
            "latitude": _rung_coord(
                "geocode", "latitude", item.get("lat"), -90.0, 90.0),
            "longitude": _rung_coord(
                "geocode", "longitude", item.get("lon"),
                -180.0, 180.0),
            "category": _opt_str("geocode", "category",
                                 item.get("category")),
            "type": _opt_str("geocode", "type", item.get("type")),
            "importance": importance,
            "osm_type": _opt_str("geocode", "osm_type",
                                 item.get("osm_type")),
            "osm_id": _opt_id("geocode", "osm_id",
                              item.get("osm_id")),
            "bounding_box": bbox,
            "address": address,
            "provenance": _prov("geocode", now)})
    return {"ok": True, "action": "geocode", "query": query,
            "count": len(rows), "results": rows,
            "empty_named": len(rows) == 0,
            "truncated_named": len(data) > limit,
            "provenance": _prov("geocode", now)}


def _reverse(lat: float, lon: float, zoom: int, fetch: Callable,
             now: float) -> dict:
    qs = urllib.parse.urlencode({
        "lat": lat, "lon": lon, "format": "jsonv2", "zoom": zoom,
        "addressdetails": 1})
    data = fetch(f"https://nominatim.openstreetmap.org/reverse?{qs}")
    if not isinstance(data, dict) or "display_name" not in data:
        raise ValueError("reverse rung shape: no address for point")
    display = data.get("display_name")
    if not isinstance(display, str) or not display.strip():
        raise ValueError(
            "reverse rung shape: display_name must be a "
            "non-empty string")
    if "lat" in data:
        _rung_coord("reverse", "latitude", data.get("lat"),
                    -90.0, 90.0)
    if "lon" in data:
        _rung_coord("reverse", "longitude", data.get("lon"),
                    -180.0, 180.0)
    if data.get("importance") is not None:
        _rung_number("reverse", "importance",
                     data.get("importance"), 0.0, 1.0)
    address = data.get("address")
    if address is None:
        address = {}
    if not isinstance(address, dict):
        raise ValueError(
            "reverse rung shape: address must be an object")
    _check_json_finite("reverse", "address", address)
    return {"ok": True, "action": "reverse",
            "point": {"latitude": lat, "longitude": lon},
            "zoom": zoom, "display_name": display,
            "category": _opt_str("reverse", "category",
                                 data.get("category")),
            "type": _opt_str("reverse", "type", data.get("type")),
            "osm_type": _opt_str("reverse", "osm_type",
                                 data.get("osm_type")),
            "osm_id": _opt_id("reverse", "osm_id",
                              data.get("osm_id")),
            "address": address,
            "provenance": _prov("reverse", now)}


def _places(category: str, lat: float, lon: float, radius: int,
            limit: int, fetch: Callable, now: float) -> dict:
    tag = _PLACE_CATEGORIES.get(category)
    if tag is None:
        return _bad(f"unknown places category {category!r}; "
                    f"vocabulary: {', '.join(sorted(_PLACE_CATEGORIES))}")
    ql = (f"[out:json][timeout:25];"
          f"(node{tag}(around:{radius},{lat},{lon});"
          f"way{tag}(around:{radius},{lat},{lon}););"
          f"out center body {limit * 3};")
    data = fetch("https://overpass-api.de/api/interpreter",
                 post_data=urllib.parse.urlencode(
                     {"data": ql}).encode())
    if not isinstance(data, dict) or \
            not isinstance(data.get("elements"), list):
        raise ValueError(
            "places rung shape: elements must be a list")
    rows = []
    skipped = 0
    for el in data["elements"]:
        if not isinstance(el, dict):
            raise ValueError(
                "places rung shape: each element must be an object")
        center = el.get("center")
        source = center if center is not None else el
        if not isinstance(source, dict):
            raise ValueError(
                "places rung shape: center must be an object")
        if "lat" not in source and "lon" not in source \
                and center is None:
            skipped += 1  # way/relation without center: named below
            continue
        ela = _rung_coord("places", "latitude", source.get("lat"),
                          -90.0, 90.0, allow_str=False)
        elo = _rung_coord("places", "longitude", source.get("lon"),
                          -180.0, 180.0, allow_str=False)
        tags = el.get("tags")
        if tags is None:
            tags = {}
        if not isinstance(tags, dict):
            raise ValueError(
                "places rung shape: tags must be an object")
        _check_json_finite("places", "tags", tags)
        distance = _haversine_m((lat, lon), (ela, elo))
        if not math.isfinite(distance):
            raise ValueError(
                "places rung shape: distance is not finite")
        rows.append({
            "name": _opt_str("places", "name", tags.get("name")),
            "latitude": ela, "longitude": elo,
            "distance_m": round(distance, 1),
            "osm_type": _opt_str("places", "osm_type",
                                 el.get("type")),
            "osm_id": _opt_id("places", "osm_id", el.get("id")),
            "tags": {k: tags[k] for k in sorted(tags)[:12]},
            "provenance": _prov("places", now)})
    rows.sort(key=lambda r: r["distance_m"])
    truncated = len(rows) > limit
    rows = rows[:limit]
    return {"ok": True, "action": "places", "category": category,
            "point": {"latitude": lat, "longitude": lon},
            "radius_m": radius, "count": len(rows), "results": rows,
            "empty_named": len(rows) == 0,
            "truncated_named": truncated,
            "skipped_without_coordinates_named": skipped,
            "provenance": _prov("places", now)}


def _profile_check(profile: Any) -> str | dict:
    if not isinstance(profile, str):
        return _bad("profile must be a string (car|foot|bike), got "
                    f"{type(profile).__name__}")
    normalized = profile.strip().lower() or "car"
    if normalized not in _PROFILES:
        return _bad(f"unknown profile {profile!r}; use car|foot|bike")
    return normalized


def _osrm_base(profile: str) -> str | dict:
    checked = _profile_check(profile)
    if isinstance(checked, dict):
        return checked
    return f"https://routing.openstreetmap.de/{_PROFILES[checked]}"


def _coord_str(points: list[tuple]) -> str:
    return ";".join(f"{lon},{lat}" for lat, lon in points)


def _finite_nonneg(value: Any) -> bool:
    return _is_num(value) and value >= 0


def _validate_route_shape(data: dict, points: list[tuple]) -> dict:
    """Refuse a route rung dressed complete with a bad shape."""
    routes = data.get("routes")
    if not isinstance(routes, list) or not routes or \
            not isinstance(routes[0], dict):
        raise ValueError("route rung shape: routes must be a "
                         "non-empty list of objects")
    route = routes[0]
    for field in ("distance", "duration"):
        if not _finite_nonneg(route.get(field)):
            raise ValueError(
                f"route rung shape: {field} must be a finite "
                f"non-negative number, got {route.get(field)!r}")
    legs = route.get("legs")
    if not isinstance(legs, list) or len(legs) != len(points) - 1:
        raise ValueError(
            f"route rung shape: legs must be {len(points) - 1} "
            f"for {len(points)} points, got "
            f"{len(legs) if isinstance(legs, list) else type(legs).__name__}")
    for leg in legs:
        if not isinstance(leg, dict) or not _finite_nonneg(
                leg.get("distance")) or not _finite_nonneg(
                leg.get("duration")):
            raise ValueError(
                "route rung shape: each leg needs finite "
                "non-negative distance/duration")
        _opt_str("route", "leg summary", leg.get("summary"))
        steps = leg.get("steps")
        if not isinstance(steps, list) or not steps:
            raise ValueError(
                "route rung shape: leg steps missing or empty; "
                "each leg must carry a non-empty steps list")
        for step in steps:
            if not isinstance(step, dict):
                raise ValueError(
                    "route rung shape: each step must be an object")
            for field in ("distance", "duration"):
                if not _finite_nonneg(step.get(field)):
                    raise ValueError(
                        f"route rung shape: step {field} must be "
                        f"a finite non-negative number, got "
                        f"{_describe(step.get(field))}")
            _opt_str("route", "step name", step.get("name"))
            maneuver = step.get("maneuver")
            if not isinstance(maneuver, dict):
                raise ValueError(
                    "route rung shape: step maneuver missing or "
                    "not an object")
            _opt_str("route", "maneuver type", maneuver.get("type"))
            _opt_str("route", "maneuver modifier",
                     maneuver.get("modifier"))
            if "location" in maneuver:
                _location_pair("route", maneuver.get("location"))
    waypoints = data.get("waypoints")
    if not isinstance(waypoints, list) or \
            len(waypoints) != len(points):
        raise ValueError(
            f"route rung shape: waypoints missing or must be "
            f"{len(points)}, got "
            f"{len(waypoints) if isinstance(waypoints, list) else type(waypoints).__name__}")
    for waypoint in waypoints:
        if not isinstance(waypoint, dict):
            raise ValueError(
                "route rung shape: each waypoint must be an object")
        _location_pair("route", waypoint.get("location"))
        if not _finite_nonneg(waypoint.get("distance")):
            raise ValueError(
                "route rung shape: waypoint snap distance must be "
                f"a finite non-negative number, got "
                f"{_describe(waypoint.get('distance'))}")
        _opt_str("route", "waypoint name", waypoint.get("name"))
    return route


def _validate_matrix_shape(data: dict, origins: list[tuple],
                           destinations: list[tuple]
                           ) -> tuple[list, list]:
    """Durations/distances must be origins x destinations exactly."""
    out = []
    for field in ("durations", "distances"):
        table = data.get(field)
        if not isinstance(table, list) or \
                len(table) != len(origins) or any(
                not isinstance(row, list) or
                len(row) != len(destinations) for row in table):
            raise ValueError(
                f"matrix rung shape: {field} must be "
                f"{len(origins)}x{len(destinations)} "
                f"(origins x destinations)")
        for row in table:
            for value in row:
                if value is not None and not _finite_nonneg(value):
                    raise ValueError(
                        f"matrix rung shape: {field} entries must "
                        f"be null or finite non-negative numbers, "
                        f"got {value!r}")
        out.append(table)
    return out[0], out[1]


def _route(points: list[tuple], profile: str, fetch: Callable,
           now: float) -> dict:
    base = _osrm_base(profile)
    if isinstance(base, dict):
        return base
    url = (f"{base}/route/v1/driving/{_coord_str(points)}"
           f"?overview=false&steps=true&annotations=duration,distance")
    data = fetch(url)
    if not isinstance(data, dict) or data.get("code") != "Ok" \
            or not data.get("routes"):
        code = data.get("code") if isinstance(data, dict) else "?"
        raise ValueError(f"route rung returned code {code!r} "
                         "(no routable path between points)")
    route = _validate_route_shape(data, points)
    legs, steps = [], []
    for leg in route.get("legs") or []:
        legs.append({"distance_m": leg.get("distance"),
                     "duration_s": leg.get("duration"),
                     "summary": leg.get("summary")})
        for step in leg.get("steps") or []:
            maneuver = step.get("maneuver") or {}
            steps.append({
                "instruction_type": maneuver.get("type"),
                "modifier": maneuver.get("modifier"),
                "road_name": step.get("name") or None,
                "distance_m": step.get("distance"),
                "duration_s": step.get("duration")})
    waypoints = [{"latitude": (w.get("location") or [None, None])[1],
                  "longitude": (w.get("location") or [None, None])[0],
                  "snapped_name": w.get("name") or None,
                  "snap_distance_m": w.get("distance")}
                 for w in data.get("waypoints") or []]
    return {"ok": True, "action": "route", "profile": profile,
            "points": [{"latitude": la, "longitude": lo}
                       for la, lo in points],
            "distance_m": route.get("distance"),
            "duration_s": route.get("duration"),
            "legs": legs, "steps": steps[:100],
            "steps_truncated_named": len(steps) > 100,
            "waypoints": waypoints,
            "provenance": _prov(
                "route", now,
                note="demo routing server; durations are free-flow "
                     "model estimates, not live traffic")}


def _matrix(origins: list[tuple], destinations: list[tuple],
            profile: str, fetch: Callable, now: float) -> dict:
    base = _osrm_base(profile)
    if isinstance(base, dict):
        return base
    points = origins + destinations
    src = ";".join(str(i) for i in range(len(origins)))
    dst = ";".join(str(len(origins) + i)
                   for i in range(len(destinations)))
    url = (f"{base}/table/v1/driving/{_coord_str(points)}"
           f"?sources={src}&destinations={dst}"
           f"&annotations=duration,distance")
    data = fetch(url)
    if not isinstance(data, dict) or data.get("code") != "Ok":
        code = data.get("code") if isinstance(data, dict) else "?"
        raise ValueError(f"matrix rung returned code {code!r}")
    durations, distances = _validate_matrix_shape(
        data, origins, destinations)
    for field, pts in (("sources", origins),
                       ("destinations", destinations)):
        if field in data:
            snaps = data[field]
            if not isinstance(snaps, list) or len(snaps) != len(pts):
                raise ValueError(
                    f"matrix rung shape: {field} must be "
                    f"{len(pts)} snapped points")
            for snap in snaps:
                if not isinstance(snap, dict):
                    raise ValueError(
                        f"matrix rung shape: each {field} entry "
                        "must be an object")
                _location_pair("matrix", snap.get("location"))
                if not _finite_nonneg(snap.get("distance")):
                    raise ValueError(
                        "matrix rung shape: snap distance must be "
                        "a finite non-negative number")
                _opt_str("matrix", "snap name", snap.get("name"))
    # A pair is unreachable if either table says null.
    unreachable = sum(
        1 for i, row in enumerate(durations)
        for j, v in enumerate(row)
        if v is None or distances[i][j] is None)
    return {"ok": True, "action": "matrix", "profile": profile,
            "origins": [{"latitude": la, "longitude": lo}
                        for la, lo in origins],
            "destinations": [{"latitude": la, "longitude": lo}
                             for la, lo in destinations],
            "durations_s": durations, "distances_m": distances,
            "unreachable_pairs_named": unreachable,
            "provenance": _prov("matrix", now)}


def _nearest(lat: float, lon: float, profile: str, fetch: Callable,
             now: float) -> dict:
    base = _osrm_base(profile)
    if isinstance(base, dict):
        return base
    data = fetch(f"{base}/nearest/v1/driving/{lon},{lat}?number=3")
    if not isinstance(data, dict) or data.get("code") != "Ok":
        code = data.get("code") if isinstance(data, dict) else "?"
        raise ValueError(f"nearest rung returned code {code!r}")
    waypoints = data.get("waypoints")
    if not isinstance(waypoints, list) or not waypoints:
        raise ValueError(
            "nearest rung shape: waypoints missing or empty; "
            "must be a non-empty list")
    rows = []
    for w in waypoints:
        if not isinstance(w, dict):
            raise ValueError(
                "nearest rung shape: each waypoint must be an object")
        wlat, wlon = _location_pair("nearest", w.get("location"))
        if not _finite_nonneg(w.get("distance")):
            raise ValueError(
                "nearest rung shape: distance must be a finite "
                f"non-negative number, got "
                f"{_describe(w.get('distance'))}")
        rows.append({
            "latitude": wlat, "longitude": wlon,
            "road_name": _opt_str("nearest", "road name",
                                  w.get("name")) or None,
            "distance_m": w.get("distance")})
    return {"ok": True, "action": "nearest", "profile": profile,
            "point": {"latitude": lat, "longitude": lon},
            "results": rows[:3],
            "truncated_named": len(rows) > 3,
            "provenance": _prov("nearest", now)}


_PUBCHEM_PROPS = ("MolecularFormula,MolecularWeight,IUPACName,"
                  "CanonicalSMILES,XLogP,HBondDonorCount,"
                  "HBondAcceptorCount,RotatableBondCount,TPSA")


def _compound(query: str, fetch: Callable, now: float) -> dict:
    if query.isdigit():
        ident = f"cid/{query}"
    elif re.search(r"[=#\[\]()/\\]", query):
        ident = "smiles/" + urllib.parse.quote(query, safe="")
    else:
        ident = "name/" + urllib.parse.quote(query, safe="")
    data = fetch("https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/"
                 f"{ident}/property/{_PUBCHEM_PROPS}/JSON")
    if not isinstance(data, dict) or \
            not isinstance(data.get("PropertyTable"), dict):
        raise ValueError(
            "compound rung shape: PropertyTable must be an object")
    props = data["PropertyTable"].get("Properties")
    if not isinstance(props, list) or not props or \
            not isinstance(props[0], dict):
        raise ValueError(f"compound rung found nothing for {query!r}")
    row = props[0]
    formula_text = row.get("MolecularFormula")
    if not isinstance(formula_text, str) or not formula_text.strip():
        raise ValueError(
            "compound rung shape: MolecularFormula must be a "
            "non-empty string")
    molecular_weight = _rung_number(
        "compound", "molecular_weight", row.get("MolecularWeight"),
        allow_str=True, positive=True)
    xlogp = row.get("XLogP")
    if xlogp is not None:
        xlogp = _rung_number("compound", "xlogp", xlogp)
    tpsa = row.get("TPSA")
    if tpsa is not None:
        tpsa = _rung_number("compound", "tpsa", tpsa, lo=0.0)
    counts = {}
    for field, key in (("HBondDonorCount", "h_bond_donors"),
                       ("HBondAcceptorCount", "h_bond_acceptors"),
                       ("RotatableBondCount", "rotatable_bonds")):
        count = row.get(field)
        if count is not None and (isinstance(count, bool) or
                                  not isinstance(count, int) or
                                  count < 0):
            raise ValueError(
                f"compound rung shape: {field} must be a "
                f"non-negative integer, got {_describe(count)}")
        counts[key] = count
    cid = row.get("CID")
    cid_valid = isinstance(cid, int) and not isinstance(cid, bool) \
        and cid > 0
    synonyms: list[str] = []
    synonyms_truncated = False
    failed_rungs: list[str] = []
    if not cid_valid:
        # No CID: never fetch cid/None, and never dress complete.
        failed_rungs = ["cid", "synonyms"]
    else:
        try:
            syn = fetch("https://pubchem.ncbi.nlm.nih.gov/rest/pug/"
                        f"compound/cid/{cid}/synonyms/JSON")
            if not isinstance(syn, dict) or not isinstance(
                    syn.get("InformationList"), dict):
                raise ValueError(
                    "synonyms rung shape: InformationList must be "
                    "an object")
            information = syn["InformationList"].get("Information")
            if not isinstance(information, list) or not information \
                    or not isinstance(information[0], dict):
                raise ValueError(
                    "synonyms rung shape: Information must be a "
                    "non-empty list of objects")
            info = information[0]
            if info.get("CID") is not None and info.get("CID") != cid:
                raise ValueError(
                    "synonyms rung shape: Information CID does not "
                    "match compound CID")
            raw_synonyms = info.get("Synonym")
            if not isinstance(raw_synonyms, list) or \
                    not raw_synonyms or any(
                    not isinstance(name, str)
                    for name in raw_synonyms):
                raise ValueError(
                    "synonyms rung shape: Synonym must be a "
                    "non-empty list of strings")
            synonyms = raw_synonyms[:10]
            synonyms_truncated = len(raw_synonyms) > 10
        except Exception:
            # Partial failure is named, never dressed complete.
            synonyms = []
            failed_rungs.append("synonyms")
    local = molar_mass_of(formula_text)
    return {"ok": True, "action": "compound", "query": query,
            "cid": cid if cid_valid else None,
            "molecular_formula": formula_text,
            "molecular_weight": molecular_weight,
            "iupac_name": _opt_str("compound", "IUPACName",
                                   row.get("IUPACName")),
            "smiles": _opt_str(
                "compound", "SMILES",
                row.get("ConnectivitySMILES")
                or row.get("CanonicalSMILES")),
            "xlogp": xlogp,
            "h_bond_donors": counts["h_bond_donors"],
            "h_bond_acceptors": counts["h_bond_acceptors"],
            "rotatable_bonds": counts["rotatable_bonds"],
            "tpsa": tpsa,
            "synonyms": synonyms,
            "synonyms_truncated_named": synonyms_truncated,
            "partial": bool(failed_rungs),
            "failed_rungs_named": failed_rungs,
            "local_molar_mass_check": (
                local.get("molar_mass_g_per_mol")
                if "ok" not in local else None),
            "provenance": _prov("compound", now)}


def _formula_search(formula: str, limit: int, fetch: Callable,
                    now: float) -> dict:
    comp = parse_formula(formula)
    if "ok" in comp:
        return comp
    normalized = formula.replace(" ", "")
    data = fetch("https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/"
                 f"fastformula/{urllib.parse.quote(normalized, safe='')}"
                 f"/property/MolecularFormula,MolecularWeight,"
                 f"IUPACName/JSON?MaxRecords={limit}")
    if not isinstance(data, dict) or \
            not isinstance(data.get("PropertyTable"), dict):
        raise ValueError(
            "formula rung shape: PropertyTable must be an object")
    props = data["PropertyTable"].get("Properties")
    if not isinstance(props, list):
        raise ValueError(
            "formula rung shape: Properties must be a list")
    # Enforce the limit cap on rows even if the rung over-returns.
    rows = []
    for p in props[:limit]:
        if not isinstance(p, dict):
            raise ValueError(
                "formula rung shape: each result must be an object")
        cid = p.get("CID")
        if isinstance(cid, bool) or not isinstance(cid, int) \
                or cid <= 0:
            raise ValueError(
                "formula rung shape: CID must be a positive "
                f"integer, got {_describe(cid)}")
        formula_text = p.get("MolecularFormula")
        if not isinstance(formula_text, str) or \
                not formula_text.strip():
            raise ValueError(
                "formula rung shape: MolecularFormula must be a "
                "non-empty string")
        rows.append({
            "cid": cid,
            "molecular_formula": formula_text,
            "molecular_weight": _rung_number(
                "formula", "molecular_weight",
                p.get("MolecularWeight"),
                allow_str=True, positive=True),
            "iupac_name": _opt_str("formula", "IUPACName",
                                   p.get("IUPACName")),
            "provenance": _prov("formula", now)})
    return {"ok": True, "action": "formula", "formula": formula,
            "count": len(rows), "results": rows,
            "empty_named": len(rows) == 0,
            "truncated_named": len(props) > limit,
            "provenance": _prov("formula", now)}


def _element(query: str, now: float) -> dict:
    q = query.strip()
    found = None
    if q.isdigit():
        z = int(q)
        found = next((e for e in ELEMENTS.values()
                      if e["atomic_number"] == z), None)
    elif q in ELEMENTS:
        found = ELEMENTS[q]
    elif q.capitalize() in ELEMENTS:
        found = ELEMENTS[q.capitalize()]
    else:
        found = _ELEMENT_BY_NAME.get(q.lower())
    if found is None:
        return _bad(f"unknown element {query!r}; use symbol, name, "
                    "or atomic number 1..118")
    out = dict(found)
    out["electron_configuration_aufbau"] = _electron_config(
        found["atomic_number"])
    out["configuration_exception_named"] = \
        found["symbol"] in _CONFIG_EXCEPTIONS
    return {"ok": True, "action": "element", "element": out,
            "provenance": _prov("element", now)}


def _parse_points(text: str) -> list[tuple] | dict:
    """'lat,lon;lat,lon' -> points, caps refused named."""
    if not isinstance(text, str) or not text.strip():
        return _bad("points must be 'lat,lon;lat,lon'")
    parts = [p.strip() for p in text.split(";") if p.strip()]
    if not 1 <= len(parts) <= MAX_POINTS:
        return _bad(f"points must be 1..{MAX_POINTS} entries")
    points = []
    for part in parts:
        bits = part.split(",")
        if len(bits) != 2:
            return _bad(f"point {part!r} must be 'lat,lon'")
        try:
            la, lo = float(bits[0]), float(bits[1])
        except ValueError:
            return _bad(f"point {part!r} has non-numeric coordinates")
        checked = _point(la, lo)
        if isinstance(checked, dict):
            return checked
        points.append(checked)
    return points


def parse_ask(text: str) -> dict[str, Any]:
    if not isinstance(text, str):
        return _bad("ask text must be a string, got "
                    f"{type(text).__name__}")
    t = " ".join(text.strip().split())
    if not t:
        return _bad("ask text must not be empty")
    low = t.lower()
    if low in ("atlas lab status", "route place chem status"):
        return {"action": "status"}
    if low in ("atlas lab sources", "list atlas lab sources"):
        return {"action": "sources"}
    m = re.search(
        r"convert\s+(-?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?)"
        r"\s+(\S+)\s+to\s+(\S+)$", low)
    if m:
        value = float(m.group(1))
        if not math.isfinite(value):
            return _bad("convert value must be finite")
        return {"action": "convert", "value": value,
                "from_unit": m.group(2), "to_unit": m.group(3)}
    m = re.search(
        r"molar mass (?:of\s+)?([A-Za-z0-9().·\[\]{}]+)$", t)
    if m:
        return {"action": "molar_mass", "formula": m.group(1)}
    m = re.search(r"constant\s+(.+)$", low)
    if m:
        return {"action": "constants",
                "query": m.group(1).strip().replace(" ", "_")}
    m = re.search(r"element\s+(.+)$", low)
    if m:
        return {"action": "element", "query": m.group(1).strip()}
    m = re.search(r"compound\s+(.+)$", low)
    if m:
        return {"action": "compound", "query": m.group(1).strip()}
    m = re.search(r"compounds? with formula\s+([A-Za-z0-9]+)$", t)
    if m:
        return {"action": "formula", "formula": m.group(1)}
    coord = re.findall(r"(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)", t)
    # Profile only from an explicit mode phrase — a place name
    # like "Bike Town" or "Walk Street" must not change transport.
    profile = "car"
    for pattern, prof in (
            (r"\b(?:by|via)\s+(?:bike|bicycle)\b", "bike"),
            (r"\b(?:cycling|biking)\s+route\b", "bike"),
            (r"\bon\s+foot\b", "foot"),
            (r"\b(?:by|via)\s+(?:foot|walking)\b", "foot"),
            (r"\bwalking\s+route\b", "foot"),
            (r"\b(?:by|via)\s+(?:car|driving)\b", "car"),
            (r"\bdriving\s+route\b", "car")):
        if re.search(pattern, low):
            profile = prof
            break
    # Mode phrase may sit before "from" ("route By Bike from ...",
    # "route On Foot from ...") as well as after the destination.
    m = re.search(
        r"route\s+(?:(?:by|via)\s+(?:bike|bicycle|foot|walking|"
        r"car|driving)\s+|on\s+foot\s+)?from\s+(.+?)\s+to\s+(.+)$",
        t, re.I)
    if m:
        mode_tail = (r"\s+(?:by|via)\s+(?:bike|bicycle|foot|"
                     r"walking|car|driving)$|\s+on\s+foot$")
        origin = re.sub(mode_tail, "", m.group(1).strip(),
                        flags=re.I)
        destination = re.sub(mode_tail, "", m.group(2).strip(),
                             flags=re.I)
        return {"action": "route", "origin": origin,
                "destination": destination,
                "profile": profile}
    if re.search(r"\b(nearest road|snap to road)\b", low) and coord:
        return {"action": "nearest",
                "latitude": float(coord[0][0]),
                "longitude": float(coord[0][1]), "profile": profile}
    m = re.search(r"([a-z_ ]+?)\s+near\s+(-?\d+(?:\.\d+)?)\s*,\s*"
                  r"(-?\d+(?:\.\d+)?)", low)
    if m:
        cat = m.group(1).strip().replace(" ", "_")
        if cat.endswith("ies"):
            cat = cat[:-3] + "y"
        elif cat.endswith("s"):
            cat = cat[:-1]
        if cat in _PLACE_CATEGORIES:
            return {"action": "places", "category": cat,
                    "latitude": float(m.group(2)),
                    "longitude": float(m.group(3))}
    m = re.search(r"what(?:'s| is) at\s+(-?\d+(?:\.\d+)?)\s*,\s*"
                  r"(-?\d+(?:\.\d+)?)", low)
    if m:
        return {"action": "reverse",
                "latitude": float(m.group(1)),
                "longitude": float(m.group(2))}
    m = re.search(r"(?:where is|geocode|find place)\s+(.+)$", t, re.I)
    if m:
        return {"action": "geocode", "query": m.group(1).strip()}
    m = re.search(r"brief (?:for|on)\s+(.+)$", t, re.I)
    if m:
        return {"action": "brief", "query": m.group(1).strip()}
    return _bad("could not parse ask; try 'route from Lagos to "
                "Ibadan', 'pharmacies near 6.52, 3.38', 'element "
                "iron', 'compound caffeine', 'molar mass of H2SO4', "
                "'convert 5 miles to km'")


def route_place_chem(action: str = "status", query: str = "",
                     text: str = "", latitude: Any = None,
                     longitude: Any = None, category: str = "",
                     radius_m: Any = 2000, limit: Any = 10,
                     profile: str = "car", points: str = "",
                     origins: str = "", destinations: str = "",
                     origin: str = "", destination: str = "",
                     formula: str = "", value: Any = None,
                     from_unit: str = "", to_unit: str = "",
                     zoom: Any = 14,
                     fetch: Callable | None = None,
                     now: float | None = None) -> dict[str, Any]:
    # Type guards first: non-string action/profile/category/units
    # (and every other string field) is named bad_input, never a
    # raised AttributeError or a mislabelled rung failure.
    if not isinstance(action, str):
        return _bad("action must be a string, got "
                    f"{type(action).__name__}")
    for field_name, field_value in (
            ("query", query), ("text", text),
            ("category", category), ("profile", profile),
            ("points", points), ("origins", origins),
            ("destinations", destinations), ("origin", origin),
            ("destination", destination), ("formula", formula),
            ("from_unit", from_unit), ("to_unit", to_unit)):
        if not isinstance(field_value, str):
            return _bad(f"{field_name} must be a string, got "
                        f"{type(field_value).__name__}")
    if fetch is not None and not callable(fetch):
        return _bad("fetch must be callable")
    if now is not None and not _is_num(now):
        return _bad("now must be a finite number")
    fetch = fetch or _fetch_json
    now = time.time() if now is None else float(now)
    action = action.strip().lower() or "status"
    if action not in ACTIONS:
        return _bad(f"unknown action {action!r}; use "
                    + "|".join(ACTIONS))
    if action == "ask":
        parsed = parse_ask(text or query)
        if "ok" in parsed:
            return parsed
        merged = dict(parsed)
        merged.setdefault("fetch", fetch)
        merged.setdefault("now", now)
        return route_place_chem(**merged)
    if action == "status":
        return {"ok": True, "action": "status",
                "actions": list(ACTIONS),
                "place_categories": sorted(_PLACE_CATEGORIES),
                "profiles": ["car", "foot", "bike"],
                "elements": len(ELEMENTS),
                "constants": sorted(CONSTANTS),
                "caps": {"limit": MAX_LIMIT, "points": MAX_POINTS,
                         "radius_m": MAX_RADIUS_M,
                         "query_chars": MAX_QUERY},
                "provenance": {"organ": "route_place_chem",
                               "action": "status",
                               "retrieved_at": now}}
    if action == "sources":
        return {"ok": True, "action": "sources",
                "sources": dict(_SOURCES),
                "allowed_hosts": sorted(ALLOWED_HOSTS),
                "provenance": {"organ": "route_place_chem",
                               "action": "sources",
                               "retrieved_at": now}}
    lim = _int("limit", limit, 1, MAX_LIMIT)
    if isinstance(lim, dict):
        return lim
    try:
        if action == "geocode":
            q = _query_text("query", query)
            if isinstance(q, dict):
                return q
            return _geocode(q, lim, fetch, now)
        if action == "reverse":
            pt = _point(latitude, longitude)
            if isinstance(pt, dict):
                return pt
            zm = _int("zoom", zoom, 0, 18)
            if isinstance(zm, dict):
                return zm
            return _reverse(pt[0], pt[1], zm, fetch, now)
        if action == "places":
            pt = _point(latitude, longitude)
            if isinstance(pt, dict):
                return pt
            rad = _int("radius_m", radius_m, 50, MAX_RADIUS_M)
            if isinstance(rad, dict):
                return rad
            cat = (category or query or "").strip().lower() \
                .replace(" ", "_")
            return _places(cat, pt[0], pt[1], rad, lim, fetch, now)
        if action in ("route", "matrix", "nearest"):
            prof = _profile_check(profile)
            if isinstance(prof, dict):
                return prof
            if action == "nearest":
                pt = _point(latitude, longitude)
                if isinstance(pt, dict):
                    return pt
                return _nearest(pt[0], pt[1], prof, fetch, now)
            if action == "matrix":
                org = _parse_points(origins)
                if isinstance(org, dict):
                    return org
                dst = _parse_points(destinations)
                if isinstance(dst, dict):
                    return dst
                return _matrix(org, dst, prof, fetch, now)
            if points:
                pts = _parse_points(points)
                if isinstance(pts, dict):
                    return pts
                if len(pts) < 2:
                    return _bad("route needs at least 2 points")
                return _route(pts, prof, fetch, now)
            # place-name route: geocode both ends first
            ends = []
            for label, name in (("origin", origin),
                                ("destination", destination)):
                q = _query_text(label, name)
                if isinstance(q, dict):
                    return q
                geo = _geocode(q, 1, fetch, now)
                if not geo["results"]:
                    return _rung(f"geocode found nothing for "
                                 f"{label} {q!r}")
                top = geo["results"][0]
                ends.append((top["latitude"], top["longitude"]))
            out = _route(ends, prof, fetch, now)
            if out.get("ok"):
                out["origin_name"] = origin
                out["destination_name"] = destination
            return out
        if action == "element":
            q = _query_text("query", query or text)
            if isinstance(q, dict):
                return q
            return _element(q, now)
        if action == "compound":
            q = _query_text("query", query or text)
            if isinstance(q, dict):
                return q
            return _compound(q, fetch, now)
        if action == "formula":
            f = _query_text("formula", formula or query)
            if isinstance(f, dict):
                return f
            return _formula_search(f, lim, fetch, now)
        if action == "molar_mass":
            f = _query_text("formula", formula or query)
            if isinstance(f, dict):
                return f
            out = molar_mass_of(f)
            if "ok" in out:
                return out
            return {"ok": True, "action": "molar_mass",
                    "formula": f, **out,
                    "provenance": _prov("molar_mass", now)}
        if action == "constants":
            q = (query or text or "").strip().lower() \
                .replace(" ", "_")
            if not q:
                return {"ok": True, "action": "constants",
                        "constants": {k: dict(v) for k, v in
                                      sorted(CONSTANTS.items())},
                        "provenance": _prov("constants", now)}
            key = _CONSTANT_ALIASES.get(q, q)
            if key not in CONSTANTS:
                return _bad(f"unknown constant {q!r}; known: "
                            + ", ".join(sorted(CONSTANTS)))
            return {"ok": True, "action": "constants", "name": key,
                    **CONSTANTS[key],
                    "provenance": _prov("constants", now)}
        if action == "convert":
            if value is None or not from_unit or not to_unit:
                return _bad("convert needs value, from_unit, to_unit")
            out = _convert(value, from_unit, to_unit)
            if "ok" in out:
                return out
            return {"ok": True, "action": "convert", **out,
                    "provenance": _prov("convert", now)}
        if action == "brief":
            q = _query_text("query", query or text)
            if isinstance(q, dict):
                return q
            prof = _profile_check(profile)
            if isinstance(prof, dict):
                return prof
            cat = (category or "cafe").strip().lower() \
                .replace(" ", "_")
            if cat not in _PLACE_CATEGORIES:
                return _bad(
                    f"unknown places category {cat!r}; vocabulary: "
                    f"{', '.join(sorted(_PLACE_CATEGORIES))}")
            try:
                geo = _geocode(q, 1, fetch, now)
            except Exception as exc:
                # Brief over a bad geocode names the failed rung.
                return {"ok": False, "error_kind": "rung_failed",
                        "error": f"brief rung failed: geocode: {exc}",
                        "action": "brief", "query": q, "parts": {},
                        "partial": True,
                        "failed_rungs_named": ["geocode"],
                        "provenance": _prov("brief", now)}
            if not geo["results"]:
                return {"ok": False, "error_kind": "rung_failed",
                        "error": f"brief rung failed: geocode found "
                                 f"nothing for {q!r}",
                        "action": "brief", "query": q, "parts": {},
                        "partial": True,
                        "failed_rungs_named": ["geocode"],
                        "provenance": _prov("brief", now)}
            top = geo["results"][0]
            pt = (top["latitude"], top["longitude"])
            parts: dict[str, Any] = {"geocode": top}
            failed = []
            for name, fn in (
                    ("nearest", lambda: _nearest(
                        pt[0], pt[1], prof, fetch, now)),
                    ("places", lambda: _places(
                        cat, pt[0], pt[1], 1000, 5, fetch, now))):
                try:
                    parts[name] = fn()
                    if not parts[name].get("ok"):
                        failed.append(name)
                except Exception as exc:  # rung down named
                    parts[name] = {"ok": False, "error": str(exc)}
                    failed.append(name)
            if destination:
                try:
                    parts["route"] = route_place_chem(
                        action="route", origin=q,
                        destination=destination, profile=prof,
                        fetch=fetch, now=now)
                    if not parts["route"].get("ok"):
                        failed.append("route")
                except Exception as exc:
                    parts["route"] = {"ok": False, "error": str(exc)}
                    failed.append("route")
            return {"ok": True, "action": "brief", "query": q,
                    "parts": parts, "partial": bool(failed),
                    "failed_rungs_named": failed,
                    "provenance": _prov("brief", now)}
    except Exception as exc:  # rung failure named, never invented
        return _rung(f"{action} rung failed: {exc}")
    return _bad(f"unhandled action {action!r}")


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "route_place_chem",
        description=(
            "Atlas-lab department: geocode/reverse/places "
            "(Nominatim/Overpass OSM), car/foot/bike routing, "
            "duration-distance matrix, nearest road (OSRM), "
            "periodic table (118 elements), PubChem compounds + "
            "formula search, local molar-mass parser, CODATA/SI "
            "constants, unit conversion, place briefs, provenance "
            "on every row, rung-down named. Plain words: 'route "
            "from Lagos to Ibadan', 'pharmacies near 6.52, 3.38', "
            "'element iron', 'compound caffeine', 'molar mass of "
            "H2SO4', 'convert 5 miles to km'. Actions: status|"
            "sources|geocode|reverse|places|route|matrix|nearest|"
            "element|compound|formula|molar_mass|constants|"
            "convert|brief|ask."),
        capability=Capability.NET_OUT,
        action_capabilities={
            "status": Capability.MEM_READ,
            "sources": Capability.MEM_READ,
            "geocode": Capability.NET_OUT,
            "reverse": Capability.NET_OUT,
            "places": Capability.NET_OUT,
            "route": Capability.NET_OUT,
            "matrix": Capability.NET_OUT,
            "nearest": Capability.NET_OUT,
            "element": Capability.MEM_READ,
            "compound": Capability.NET_OUT,
            "formula": Capability.NET_OUT,
            "molar_mass": Capability.MEM_READ,
            "constants": Capability.MEM_READ,
            "convert": Capability.MEM_READ,
            "brief": Capability.NET_OUT,
            "ask": Capability.NET_OUT,
        },
        needs_brain=False,
        annotations={"idempotent": True, "open_world": True},
        metadata={"graph": {
            "inputs": ["geo.point", "text.query", "chem.formula"],
            "outputs": ["geo.place", "geo.route", "geo.matrix",
                        "chem.element", "chem.compound",
                        "science.constant", "science.conversion"],
            "cost": ["network", "local"],
            "latency": ["network", "local"],
            "idempotency": "true",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — status|sources|geocode|reverse|places|"
                      "route|matrix|nearest|element|compound|"
                      "formula|molar_mass|constants|convert|brief|ask",
            "query": "str — place/element/compound/constant (<=200)",
            "text": "str — plain words for ask",
            "latitude": "float — -90..90",
            "longitude": "float — -180..180",
            "category": "str — places category vocabulary",
            "radius_m": "int — places radius 50..20000",
            "limit": "int — page size 1..25",
            "profile": "str — car|foot|bike",
            "points": "str — route 'lat,lon;lat,lon' (2..8)",
            "origins": "str — matrix origins 'lat,lon;...' (<=8)",
            "destinations": "str — matrix destinations (<=8)",
            "origin": "str — route origin place name",
            "destination": "str — route destination place name",
            "formula": "str — molecular formula e.g. CuSO4·5H2O",
            "value": "float — convert value",
            "from_unit": "str — convert source unit",
            "to_unit": "str — convert target unit",
            "zoom": "int — reverse zoom 0..18",
        },
        examples=["route from Lagos to Ibadan",
                  "pharmacies near 6.52, 3.38",
                  "where is Lekki Phase 1",
                  "element iron",
                  "compound caffeine",
                  "molar mass of H2SO4",
                  "convert 5 miles to km"],
    )
    def route_place_chem_tool(
            action: str = "status", query: str = "", text: str = "",
            latitude: Any = None, longitude: Any = None,
            category: str = "", radius_m: Any = 2000,
            limit: Any = 10, profile: str = "car", points: str = "",
            origins: str = "", destinations: str = "",
            origin: str = "", destination: str = "",
            formula: str = "", value: Any = None,
            from_unit: str = "", to_unit: str = "",
            zoom: Any = 14) -> dict[str, Any]:
        return route_place_chem(
            action=action, query=query, text=text,
            latitude=latitude, longitude=longitude,
            category=category, radius_m=radius_m, limit=limit,
            profile=profile, points=points, origins=origins,
            destinations=destinations, origin=origin,
            destination=destination, formula=formula, value=value,
            from_unit=from_unit, to_unit=to_unit, zoom=zoom)
