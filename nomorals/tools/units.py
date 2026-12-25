"""Units query composition (wave 97).

One organ over the pure-python unit table that used to live
inside the endpoint module — composed the way waves 83-96
composed the other parity departments: convert plus a paged
``table`` (one value expressed in every unit of its
dimension), paged ``units``/``dimensions`` catalogues, a
no-network ``status``/``home``, honest ``bad_input`` (unknown
unit, cross-dimension, non-finite value, bad paging — all
before any work), exact SI/imperial factors with provenance
named (computed locally, never dressed as fetched), and
plain-words rendering for TG/WA parity. Temperature stays
affine (c/f/k), never a factor.
"""
from __future__ import annotations

import math

UNITS_QUERY_ACTIONS = ("convert", "table", "units",
                       "dimensions", "status", "home")
_SOURCE = ("computed locally from exact SI/imperial "
           "definitions — no network, no key")

#: unit -> (dimension, factor to the dimension's base unit)
_UNITS: dict[str, tuple[str, float]] = {
    # length (base: metre)
    "mm": ("length", 0.001), "cm": ("length", 0.01),
    "m": ("length", 1.0), "metre": ("length", 1.0),
    "meter": ("length", 1.0), "km": ("length", 1000.0),
    "in": ("length", 0.0254), "inch": ("length", 0.0254),
    "inches": ("length", 0.0254), "ft": ("length", 0.3048),
    "feet": ("length", 0.3048), "yd": ("length", 0.9144),
    "mi": ("length", 1609.344), "mile": ("length", 1609.344),
    "miles": ("length", 1609.344), "nmi": ("length", 1852.0),
    # mass (base: kilogram)
    "mg": ("mass", 1e-6), "g": ("mass", 0.001),
    "gram": ("mass", 0.001), "kg": ("mass", 1.0),
    "t": ("mass", 1000.0), "tonne": ("mass", 1000.0),
    "oz": ("mass", 0.028349523125),
    "lb": ("mass", 0.45359237), "lbs": ("mass", 0.45359237),
    "stone": ("mass", 6.35029318),
    # volume (base: litre)
    "ml": ("volume", 0.001), "l": ("volume", 1.0),
    "litre": ("volume", 1.0), "liter": ("volume", 1.0),
    "cl": ("volume", 0.01), "gal": ("volume", 3.785411784),
    "qt": ("volume", 0.946352946), "pt": ("volume", 0.473176473),
    "cup": ("volume", 0.2365882365),
    "tbsp": ("volume", 0.0147867648),
    "tsp": ("volume", 0.00492892159),
    "floz": ("volume", 0.0295735295625),
    # area (base: square metre)
    "m2": ("area", 1.0), "sqm": ("area", 1.0),
    "cm2": ("area", 0.0001), "km2": ("area", 1e6),
    "ha": ("area", 10000.0), "acre": ("area", 4046.8564224),
    "ft2": ("area", 0.09290304), "sqft": ("area", 0.09290304),
    "mi2": ("area", 2589988.110336),
    # speed (base: m/s)
    "m/s": ("speed", 1.0), "km/h": ("speed", 1 / 3.6),
    "kph": ("speed", 1 / 3.6), "mph": ("speed", 0.44704),
    "kn": ("speed", 0.514444444444),
    "knot": ("speed", 0.514444444444),
    # time (base: second)
    "ms": ("time", 0.001), "s": ("time", 1.0),
    "sec": ("time", 1.0), "min": ("time", 60.0),
    "h": ("time", 3600.0), "hr": ("time", 3600.0),
    "day": ("time", 86400.0), "week": ("time", 604800.0),
    # data (base: byte)
    "b": ("data", 1.0), "kb": ("data", 1000.0),
    "mb": ("data", 1e6), "gb": ("data", 1e9),
    "tb": ("data", 1e12), "kib": ("data", 1024.0),
    "mib": ("data", 1024.0 ** 2), "gib": ("data", 1024.0 ** 3),
    "tib": ("data", 1024.0 ** 4),
    # pressure (base: pascal)
    "pa": ("pressure", 1.0), "kpa": ("pressure", 1000.0),
    "bar": ("pressure", 100000.0), "atm": ("pressure", 101325.0),
    "psi": ("pressure", 6894.757293168),
    "mmhg": ("pressure", 133.322387415),
    # energy (base: joule)
    "j": ("energy", 1.0), "kj": ("energy", 1000.0),
    "cal": ("energy", 4.184), "kcal": ("energy", 4184.0),
    "wh": ("energy", 3600.0), "kwh": ("energy", 3600000.0),
    # power (base: watt)
    "w": ("power", 1.0), "kw": ("power", 1000.0),
    "hp": ("power", 745.6998715822702),
    # angle (base: radian)
    "rad": ("angle", 1.0), "deg": ("angle", math.pi / 180),
    "degree": ("angle", math.pi / 180),
    "grad": ("angle", math.pi / 200),
    # frequency (base: hertz)
    "hz": ("frequency", 1.0), "khz": ("frequency", 1000.0),
    "mhz": ("frequency", 1e6), "ghz": ("frequency", 1e9),
    "rpm": ("frequency", 1 / 60),
}

_TEMP = {"c", "celsius", "f", "fahrenheit", "k", "kelvin"}


def _dimension(unit):
    if unit in _TEMP:
        return "temperature"
    row = _UNITS.get(unit)
    return row[0] if row else None


def convert_units(value: float, from_unit: str,
                  to_unit: str) -> float:
    """Convert ``value`` from one unit to another, same dimension."""
    f, t = from_unit.lower(), to_unit.lower()
    if f in _TEMP or t in _TEMP:
        if f not in _TEMP or t not in _TEMP:
            raise ValueError(
                f"cannot convert temperature {from_unit!r} "
                f"to {to_unit!r}")
        c = {"c": value, "celsius": value,
             "f": (value - 32) * 5 / 9,
             "fahrenheit": (value - 32) * 5 / 9,
             "k": value - 273.15, "kelvin": value - 273.15}[f]
        return {"c": c, "celsius": c, "f": c * 9 / 5 + 32,
                "fahrenheit": c * 9 / 5 + 32,
                "k": c + 273.15, "kelvin": c + 273.15}[t]
    if f not in _UNITS:
        raise ValueError(f"unknown unit {from_unit!r}")
    if t not in _UNITS:
        raise ValueError(f"unknown unit {to_unit!r}")
    dim_f, fac_f = _UNITS[f]
    dim_t, fac_t = _UNITS[t]
    if dim_f != dim_t:
        raise ValueError(
            f"cannot convert {dim_f} ({from_unit}) to "
            f"{dim_t} ({to_unit})")
    return value * fac_f / fac_t


def _err(message):
    return {"ok": False, "error": message,
            "error_kind": "bad_input"}


def _int(name, value):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be an integer, "
                         f"got {value!r}")
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be an integer") from None


def units_query(action="convert", *, value=1, from_unit="km",
                to_unit="mi", dimension="", limit=20, offset=0):
    """Units composition; see module docstring.

    ``table`` pages ``value`` expressed in every unit of
    ``from_unit``'s dimension; ``units`` pages the catalogue
    (optionally one ``dimension``); ``dimensions`` pages the
    dimension list with unit counts.
    """
    act = (action or "convert").strip().lower()
    act = {"list": "units", "all": "table"}.get(act, act)
    if act not in UNITS_QUERY_ACTIONS:
        return _err(f"unknown action {action!r}; actions are "
                    + ", ".join(UNITS_QUERY_ACTIONS))
    try:
        limit, offset = _int("limit", limit), _int("offset", offset)
    except ValueError as exc:
        return _err(str(exc))
    if limit < 1 or offset < 0:
        return _err("limit >= 1, offset >= 0")
    limit = min(limit, 100)
    if isinstance(value, bool):
        return _err("value must be a number")
    try:
        value = float(value)
    except (TypeError, ValueError):
        return _err("value must be a number")
    if not math.isfinite(value):
        return _err("value must be finite")
    frm = str(from_unit or "").strip().lower()
    to = str(to_unit or "").strip().lower()
    dim = str(dimension or "").strip().lower()
    dims = sorted({d for d, _ in _UNITS.values()}
                  | {"temperature"})
    if act in ("status", "home"):
        return {"ok": True, "action": act,
                "actions": list(UNITS_QUERY_ACTIONS),
                "dimensions": dims,
                "unit_count": len(_UNITS) + len(_TEMP),
                "source": _SOURCE,
                "text": ("📐 Units convert/table/units/"
                         "dimensions — " + _SOURCE
                         + ". Dimensions: " + ", ".join(dims))}
    if act == "dimensions":
        rows = [{"dimension": d,
                 "units": sum(1 for u in list(_UNITS) + list(_TEMP)
                              if _dimension(u) == d)}
                for d in dims]
        page = rows[offset:offset + limit]
        return {"ok": True, "action": act, "dimensions": page,
                "count": len(page), "total": len(rows),
                "has_more": offset + limit < len(rows),
                "source": _SOURCE,
                "text": format_units_query(
                    {"action": act, "dimensions": page,
                     "total": len(rows),
                     "has_more": offset + limit < len(rows)})}
    if act == "units":
        if dim and dim not in dims:
            return _err(f"unknown dimension {dimension!r}; "
                        "dimensions are " + ", ".join(dims))
        names = sorted(u for u in list(_UNITS) + list(_TEMP)
                       if not dim or _dimension(u) == dim)
        page = names[offset:offset + limit]
        return {"ok": True, "action": act, "units": page,
                "dimension": dim or None, "count": len(page),
                "total": len(names),
                "has_more": offset + limit < len(names),
                "source": _SOURCE,
                "text": format_units_query(
                    {"action": act, "units": page,
                     "total": len(names),
                     "has_more": offset + limit < len(names)})}
    if not frm or _dimension(frm) is None:
        return _err(f"unknown unit {from_unit!r}")
    if act == "convert":
        if not to or _dimension(to) is None:
            return _err(f"unknown unit {to_unit!r}")
        try:
            converted = convert_units(value, frm, to)
        except ValueError as exc:
            return _err(str(exc))
        return {"ok": True, "action": act, "value": value,
                "from": frm, "to": to, "converted": converted,
                "dimension": _dimension(frm), "source": _SOURCE,
                "text": f"📐 {value:g} {frm} = "
                        f"{converted:g} {to}"}
    names = sorted(u for u in list(_UNITS) + list(_TEMP)
                   if _dimension(u) == _dimension(frm))
    rows = [{"unit": u,
             "converted": convert_units(value, frm, u)}
            for u in names]
    page = rows[offset:offset + limit]
    return {"ok": True, "action": act, "value": value,
            "from": frm, "dimension": _dimension(frm),
            "rows": page, "count": len(page),
            "total": len(rows),
            "has_more": offset + limit < len(rows),
            "source": _SOURCE,
            "text": format_units_query(
                {"action": act, "value": value, "from": frm,
                 "rows": page, "total": len(rows),
                 "has_more": offset + limit < len(rows)})}


def format_units_query(out):
    """Plain-words rendering (TG/WA parity, no markup)."""
    if not out.get("ok", True):
        return out.get("error", "")
    act = out.get("action")
    if act == "table":
        lines = [f"📐 {out['value']:g} {out['from']} ="]
        lines += [f"{r['converted']:g} {r['unit']}"
                  for r in out["rows"]]
        if out.get("has_more"):
            lines.append(f"({out['total']} units — ask with a "
                         "higher offset for more)")
        return "\n".join(lines)
    if act == "units":
        text = "📐 Units: " + ", ".join(out["units"])
        if out.get("has_more"):
            text += (f" ({out['total']} total — ask with a "
                     "higher offset for more)")
        return text
    if act == "dimensions":
        return "📐 Dimensions: " + ", ".join(
            f"{r['dimension']} ({r['units']})"
            for r in out["dimensions"])
    return out.get("text", "")
