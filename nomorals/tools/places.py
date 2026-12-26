"""places — food / hotels / places query composition (6b).

The missing life-services organ: ONE composed query surface
over the keyless OpenStreetMap federation that already exists
behind the maps gazetteer (Nominatim, then Overpass —
``nomorals.maps.providers.LiveGeocodeProvider``), wired as the
``places`` brain tool (see :func:`register`).  No new network
code, no credentials, no spend: this module composes category
searches (restaurants, hotels, groceries, general places),
validates before any provider touch, pages inside a declared
window, names its source rung, and names what OSM does not
know (rating / price / hours / availability stay ``unknown``
— never invented, never dressed as checked).

Honesty rules, mirroring the parity-wave query compositions
(weather/travel/map):

* garbage refuses structured (``bad_input``) before the
  provider is touched — bool/non-int limit/offset, unknown
  action or category, non-string or over-long query/near,
  unknown kwargs; refusal echoes are bounded;
* paging is honest inside a declared window: the provider
  seam answers one bounded fetch, so ``offset + limit`` may
  not exceed ``MAX_WINDOW`` (50) — past it the query refuses
  by name instead of returning a short/empty page with
  ``has_more=False`` for rows that exist but are unreachable
  through this seam; narrow the query/near instead.  Inside
  the window one probe row past the page measures
  ``has_more``, and ``total_is_floor`` names a fetch that hit
  the cap (dropped rows can eat the probe);
* provider materialization is bounded: at most the fetched
  window of candidates is iterated, however many the provider
  yields, and row name/kind text is length-capped;
* the live federation runs only when owner policy permits
  (``NM_MAPS_GEOCODE_FEDERATION``), exactly as the gazetteer
  gates it; policy off answers ``not_configured`` by name
  instead of silently reaching the network or faking rows.
  The ``provider=`` seam exists for tests/fixtures only — the
  registered brain door never passes it, so no wired surface
  can bypass the policy gate;
* provider failure is ``provider_unavailable`` with the rung
  error named (bounded); an empty answer is an empty answer,
  not a success dressed with invented places;
* booking / ordering / reserving are NOT this slice: they
  refuse ``spend_gate`` by name (a separate claim with the
  finance capability gate and confirm flow);
* ``status``/``home`` touch nothing — no provider construction
  that opens a socket, no store.

Chat verbs and an HTTP endpoint remain follow-on claims; the
brain tool registered here delegates to this composition, so
every future door answers identically by construction.
"""

from __future__ import annotations

import itertools
import math
import os
from typing import Any

__all__ = ["places_query", "format_places_query", "CATEGORIES",
           "MAX_WINDOW", "register"]

# Category -> the OSM search term composed with the place/near
# text.  Aliases collapse to one canonical category so every
# door spells the answer the same way.
_CATEGORIES: dict[str, str] = {
    "food": "restaurant",
    "restaurant": "restaurant",
    "restaurants": "restaurant",
    "cafe": "cafe",
    "cafes": "cafe",
    "hotel": "hotel",
    "hotels": "hotel",
    "stay": "hotel",
    "stays": "hotel",
    "lodging": "hotel",
    "grocery": "supermarket",
    "groceries": "supermarket",
    "supermarket": "supermarket",
    "pharmacy": "pharmacy",
    "place": "",
    "places": "",
    "poi": "",
}
_CANONICAL: dict[str, str] = {
    "restaurant": "food", "restaurants": "food",
    "cafes": "cafe", "hotels": "hotel", "stay": "hotel",
    "stays": "hotel", "lodging": "hotel",
    "groceries": "grocery", "supermarket": "grocery",
    "places": "place", "poi": "place",
}
CATEGORIES = ("food", "cafe", "hotel", "grocery", "pharmacy",
              "place")

_ACTIONS = ("status", "home", "search") + CATEGORIES
_SPEND_ACTIONS = ("book", "booking", "reserve", "reservation",
                  "order", "checkout", "pay")
_SOURCE = "OpenStreetMap federation (Nominatim/Overpass)"
_GAPS = ("rating", "price", "opening_hours", "availability")

#: Declared paging window: offset+limit may not exceed this.
#: The federation seam answers one bounded fetch (Nominatim's
#: own ceiling is 50), so rows past the window are unreachable
#: through it and paging there must refuse, not lie empty.
MAX_WINDOW = 50
_MAX_LIMIT = 50
_MAX_TEXT = 200        # query / near characters
_MAX_NAME = 200        # provider row name characters kept
_MAX_KIND = 64         # provider row kind characters kept
_MAX_ECHO = 64         # caller-input echo in refusals
_MAX_ERROR = 200       # provider error echo


def _echo(value: Any) -> str:
    text = value if isinstance(value, str) else repr(value)
    text = text.strip()
    if len(text) > _MAX_ECHO:
        text = text[:_MAX_ECHO] + "…"
    return text


def _bad(action: str, msg: str,
         kind: str = "bad_input") -> dict[str, Any]:
    return {"ok": False, "action": _echo(action),
            "error_kind": kind, "error": msg, "source": _SOURCE}


def _federation_permitted() -> bool:
    return os.environ.get(
        "NM_MAPS_GEOCODE_FEDERATION", "").strip().lower() in (
            "1", "true", "yes", "on")


def _default_provider() -> Any:
    """The wired keyless chain; construction opens no socket."""
    from ..maps.providers import live_geocode_provider

    return live_geocode_provider()


def _capped(text: str, cap: int) -> str:
    text = text.strip()
    return text if len(text) <= cap else text[:cap] + "…"


def _row(candidate: Any, category: str) -> dict[str, Any] | None:
    """One provider candidate as a place row, or None when it
    carries no usable name/coordinate (dropped, never repaired
    with invented values)."""
    def get(key: str) -> Any:
        if isinstance(candidate, dict):
            return candidate.get(key)
        return getattr(candidate, key, None)

    name = get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    lat, lon = get("lat"), get("lon")
    for value, bound in ((lat, 90.0), (lon, 180.0)):
        if isinstance(value, bool) \
                or not isinstance(value, (int, float)) \
                or not math.isfinite(float(value)) \
                or not -bound <= float(value) <= bound:
            return None
    kind = get("kind")
    return {
        "name": _capped(name, _MAX_NAME),
        "category": category,
        "kind": _capped(kind, _MAX_KIND)
        if isinstance(kind, str) and kind.strip() else "place",
        "lat": float(lat),
        "lon": float(lon),
        # OSM federation carries none of these; unknown stays
        # unknown until a provider that knows them is wired.
        "rating": None,
        "price": None,
        "opening_hours": None,
        "availability": None,
    }


def places_query(action: str = "status", *, query: str = "",
                 category: str = "", near: str = "",
                 limit: int = 10, offset: int = 0,
                 provider: Any = None,
                 **unknown: Any) -> dict[str, Any]:
    """Composed food/hotels/places search.

    ``search`` needs a category and/or query text; the category
    actions (``food``/``hotel``/…, aliases like ``restaurant``
    included) are shorthand for ``search`` with that category.
    ``near`` scopes the search text ("restaurant in Lekki");
    with neither query nor near there is nothing honest to
    search for, so it refuses instead of defaulting to some
    other city.  Paging stays inside ``MAX_WINDOW``.
    """
    if not isinstance(action, str):
        return _bad("", "action must be a string")
    action = action.strip().lower() or "status"
    if action in _SPEND_ACTIONS:
        return _bad(
            action,
            "booking/ordering is not wired: it needs the "
            "finance capability gate and a confirm flow "
            "(separate claim) — search only here",
            kind="spend_gate")
    if unknown:
        names = sorted(_echo(name) for name in unknown)
        shown = ", ".join(names[:8])
        if len(names) > 8:
            shown += f", … (+{len(names) - 8} more)"
        return _bad(action, "unknown argument(s): " + shown)
    # Category aliases are actions too ("restaurant" == "food").
    action = _CANONICAL.get(action, action)
    if action not in _ACTIONS:
        return _bad(action, f"unknown places action "
                    f"{_echo(action)!r} — " + " | ".join(_ACTIONS))
    for label, value in (("query", query), ("category", category),
                         ("near", near)):
        if not isinstance(value, str):
            return _bad(action, f"{label} must be a string")
    query, near = query.strip(), near.strip()
    category = category.strip().lower()
    for label, value in (("query", query), ("near", near)):
        if len(value) > _MAX_TEXT:
            return _bad(action, f"{label} is too long "
                        f"({len(value)} chars, cap {_MAX_TEXT})")
    if len(category) > _MAX_ECHO:
        return _bad(action, "category is too long "
                    f"({len(category)} chars, cap {_MAX_ECHO})")
    if action in CATEGORIES:
        if category and _CANONICAL.get(category, category) \
                != action:
            return _bad(action, f"category {_echo(category)!r} "
                        f"does not match action {action!r}")
        category = action
    if category:
        if category not in _CATEGORIES:
            return _bad(action, f"unknown category "
                        f"{_echo(category)!r} — "
                        + " | ".join(CATEGORIES))
        category = _CANONICAL.get(category, category)

    if action in ("status", "home"):
        return {
            "ok": True, "action": action, "source": _SOURCE,
            "categories": list(CATEGORIES),
            "federation_permitted": _federation_permitted(),
            "max_window": MAX_WINDOW,
            "booking": "not wired (spend gate, separate claim)",
            "unknown_fields": list(_GAPS),
            "note": "search only; rating/price/hours/"
                    "availability are unknown from OSM and are "
                    "never invented",
        }

    if isinstance(limit, bool) or not isinstance(limit, int) \
            or not 1 <= limit <= _MAX_LIMIT:
        return _bad(action, f"limit must be an integer "
                    f"1-{_MAX_LIMIT}")
    if isinstance(offset, bool) or not isinstance(offset, int) \
            or offset < 0:
        return _bad(action, "offset must be a non-negative "
                    "integer")
    if offset + limit > MAX_WINDOW:
        return _bad(
            action,
            f"paging window exceeded: offset+limit="
            f"{offset + limit} past the declared window of "
            f"{MAX_WINDOW} reachable rows — narrow the query "
            "or near place instead of paging deeper")
    if not category and not query:
        return _bad(action, "search needs a category ("
                    + " | ".join(CATEGORIES)
                    + ") and/or query text")
    if not query and not near:
        return _bad(action, "search needs query text or a "
                    "near place — no silent default city")
    term = _CATEGORIES.get(category, "")
    text = " ".join(part for part in (query, term) if part)
    if near:
        text = f"{text} in {near}" if text else near

    if provider is None:
        if not _federation_permitted():
            return _bad(
                action,
                "live place search is off: owner policy "
                "NM_MAPS_GEOCODE_FEDERATION does not permit "
                "the OpenStreetMap federation",
                kind="not_configured")
        provider = _default_provider()

    # Probe one past the page so has_more is measured, not
    # guessed from a full page.  Iteration is capped at the
    # fetch window however much the provider yields.
    fetch = offset + limit + 1
    try:
        found = provider.search(text, limit=fetch)
        candidates = list(itertools.islice(found or (), fetch))
    except Exception as exc:  # rung failure, named not faked
        return _bad(action, "place provider unavailable: "
                    + _capped(str(exc), _MAX_ERROR),
                    kind="provider_unavailable")
    rows = []
    dropped = 0
    for candidate in candidates:
        row = _row(candidate, category or "place")
        if row is None:
            dropped += 1
        else:
            rows.append(row)
    page = rows[offset:offset + limit]
    rung = getattr(provider, "name", None)
    return {
        "ok": True, "action": action, "category": category
        or "place", "query": query, "near": near,
        "search_text": text, "rows": page, "count": len(page),
        "total": len(rows),
        "total_is_floor": len(candidates) >= fetch,
        "has_more": len(rows) > offset + len(page),
        "limit": limit, "offset": offset, "dropped": dropped,
        "max_window": MAX_WINDOW,
        "source": _SOURCE,
        "rung": _capped(rung, _MAX_KIND)
        if isinstance(rung, str) and rung.strip()
        else "injected provider",
        "unknown_fields": list(_GAPS),
    }


def _text(value: Any, fallback: str = "") -> str:
    return value.strip() if isinstance(value, str) \
        and value.strip() else fallback


def _coord(value: Any, bound: float) -> float | None:
    if isinstance(value, bool) \
            or not isinstance(value, (int, float)) \
            or not math.isfinite(float(value)) \
            or not -bound <= float(value) <= bound:
        return None
    return float(value)


def format_places_query(result: dict[str, Any]) -> str:
    """One honest text rendering every door can share.

    Malformed results render as unavailable / are skipped and
    counted — the formatter never raises on a bad row."""
    if not isinstance(result, dict):
        return "places: unavailable"
    if not result.get("ok"):
        return "places: " + _capped(
            _text(result.get("error"), "unavailable"), _MAX_ERROR)
    if result.get("action") in ("status", "home"):
        state = "on" if result.get("federation_permitted") \
            else "off (owner policy)"
        return ("places: food/cafe/hotel/grocery/pharmacy/"
                f"place search via {_SOURCE}; live federation "
                f"{state}; booking not wired; rating/price/"
                "hours/availability unknown from OSM")
    category = _capped(_text(result.get("category"), "place"),
                       _MAX_KIND)
    rows = result.get("rows")
    if not isinstance(rows, list):
        return "places: unavailable (malformed result rows)"
    lines = []
    skipped = 0
    for row in rows[:MAX_WINDOW]:
        if not isinstance(row, dict):
            skipped += 1
            continue
        name = _text(row.get("name"))
        lat = _coord(row.get("lat"), 90.0)
        lon = _coord(row.get("lon"), 180.0)
        if not name or lat is None or lon is None:
            skipped += 1
            continue
        kind = _capped(_text(row.get("kind"), "place"), _MAX_KIND)
        lines.append(
            f"- {_capped(name, _MAX_NAME)} ({kind}) "
            f"{lat:.5f},{lon:.5f} — rating/price/hours unknown")
    if len(rows) > MAX_WINDOW:
        skipped += len(rows) - MAX_WINDOW
    source = _capped(_text(result.get("source"), _SOURCE),
                     _MAX_ERROR)
    if not lines:
        search = _capped(_text(result.get("search_text")),
                         _MAX_TEXT)
        note = (f" ({skipped} malformed row(s) skipped)"
                if skipped else "")
        return (f"no {category} results for {search!r} "
                f"({source}){note} — empty answer, nothing "
                "invented")
    rung = _capped(_text(result.get("rung"), source), _MAX_ERROR)
    where = _capped(_text(result.get("near"))
                    or _text(result.get("query")), _MAX_TEXT)
    out = [f"{category} near {where} ({rung}):"] + lines
    if skipped:
        out.append(f"({skipped} malformed row(s) skipped)")
    offset, count = result.get("offset"), result.get("count")
    if result.get("has_more") \
            and isinstance(offset, int) \
            and not isinstance(offset, bool) \
            and isinstance(count, int) \
            and not isinstance(count, bool):
        out.append(f"…more available (offset {offset + count})")
    elif result.get("total_is_floor"):
        out.append("…window cap reached; narrow the query "
                   "or near place for more")
    return "\n".join(out)


def register(registry: Any) -> None:
    """The ``places`` brain tool: delegates to places_query.

    No provider parameter is exposed, so the owner-policy
    federation gate inside places_query always applies."""
    from ..core.policy import Capability

    @registry.register(
        "places",
        description=(
            "Food / hotels / places search over the keyless "
            "OpenStreetMap federation (Nominatim/Overpass), "
            "only when owner policy NM_MAPS_GEOCODE_FEDERATION "
            "permits — policy off answers not_configured, "
            "never fake rows. Actions: status | search | food "
            "| cafe | hotel | grocery | pharmacy | place "
            "(aliases like restaurant/hotels work), scoped by "
            "query and/or near ('restaurants in Lekki', "
            "'hotels in Lagos'); paging inside a declared "
            "50-row window (offset+limit). Rating/price/"
            "opening_hours/availability are unknown from OSM "
            "and stay unknown. Booking/ordering refuses "
            "spend_gate — search only."
        ),
        capability=Capability.NET_OUT,
        needs_brain=False,
        annotations={"destructive": False, "idempotent": True,
                     "read_only": True, "open_world": True},
        metadata={"graph": {
            "inputs": ["text.query", "place.near",
                       "place.category"],
            "outputs": ["place.row", "place.unknown-fields"],
            "cost": ["network"],
            "latency": ["network", "local"],
            "idempotency": "true",
            "surfaces": ["brain"],
        }},
        parameters={
            "action": "str — status|search|food|cafe|hotel|"
                      "grocery|pharmacy|place",
            "query": "str — search text (e.g. a name)",
            "category": "str — food|cafe|hotel|grocery|"
                        "pharmacy|place (aliases ok)",
            "near": "str — place to search near (e.g. Lekki)",
            "limit": "int — page size 1-50 (default 10)",
            "offset": "int — page offset; offset+limit <= 50",
        },
        examples=["restaurants in Lekki", "hotels in Lagos",
                  "pharmacies near Ikeja"],
    )
    def places_tool(action: str = "status", query: str = "",
                    category: str = "", near: str = "",
                    limit: int = 10,
                    offset: int = 0) -> dict[str, Any]:
        result = places_query(action, query=query,
                              category=category, near=near,
                              limit=limit, offset=offset)
        return {**result, "text": format_places_query(result)}
