"""places — food / hotels / places query composition (6b).

The missing life-services organ, first slice: ONE composed query
surface over the keyless OpenStreetMap federation that already
exists behind the maps gazetteer (Nominatim, then Overpass —
``nomorals.maps.providers.LiveGeocodeProvider``).  No new network
code, no credentials, no spend: this module composes category
searches (restaurants, hotels, groceries, general places),
validates before any provider touch, pages without repeat/skip,
names its source rung, and names what OSM does not know
(rating / price / hours / availability stay ``unknown`` — never
invented, never dressed as checked).

Honesty rules, mirroring the parity-wave query compositions
(weather/travel/map):

* garbage refuses structured (``bad_input``) before the provider
  is touched — bool/non-int limit/offset, unknown action or
  category, non-string query/near, unknown kwargs;
* the live federation runs only when owner policy permits
  (``NM_MAPS_GEOCODE_FEDERATION``), exactly as the gazetteer
  gates it; policy off answers ``not_configured`` by name
  instead of silently reaching the network or faking rows;
* provider failure is ``provider_unavailable`` with the rung
  error named; an empty answer is an empty answer, not a
  success dressed with invented places;
* booking / ordering / reserving are NOT this slice: they
  refuse ``spend_gate`` by name (a separate claim with the
  finance capability gate and confirm flow);
* ``status``/``home`` touch nothing — no provider construction
  that opens a socket, no store.

Doors delegate to this composition so every door answers
identically by construction: the HTTP door landed in slice 2
(``GET /v1/devon/places``), the brain tool registers below
(``register`` — read-only ``net.out``, declared needs-brain
False), the CLI door is ``nm places``
(``nomorals.cmdline.commands.places``), and the chat verbs are
``/places`` / ``/food`` / ``/hotels`` (owner-only, like
``/weather``).
"""

from __future__ import annotations

import math
import os
from typing import Any

__all__ = ["register", "places_query", "format_places_query",
           "CATEGORIES"]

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


def _bad(action: str, msg: str,
         kind: str = "bad_input") -> dict[str, Any]:
    return {"ok": False, "action": action, "error_kind": kind,
            "error": msg, "source": _SOURCE}


def _federation_permitted() -> bool:
    return os.environ.get(
        "NM_MAPS_GEOCODE_FEDERATION", "").strip().lower() in (
            "1", "true", "yes", "on")


def _default_provider() -> Any:
    """The wired keyless chain; construction opens no socket."""
    from ..maps.providers import live_geocode_provider

    return live_geocode_provider()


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
        "name": name.strip(),
        "category": category,
        "kind": kind.strip() if isinstance(kind, str)
        and kind.strip() else "place",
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
    actions (``food``/``hotel``/…) are shorthand for
    ``search`` with that category.  ``near`` scopes the search
    text ("restaurant in Lekki"); with neither query nor near
    there is nothing honest to search for, so it refuses
    instead of defaulting to some other city.
    """
    if not isinstance(action, str):
        return _bad("", "action must be a string")
    action = action.strip().lower() or "status"
    if unknown:
        return _bad(action, "unknown argument(s): "
                    + ", ".join(sorted(unknown)))
    if action in _SPEND_ACTIONS:
        return _bad(
            action,
            "booking/ordering is not wired: it needs the "
            "finance capability gate and a confirm flow "
            "(separate claim) — search only here",
            kind="spend_gate")
    if action not in _ACTIONS:
        return _bad(action, f"unknown places action {action!r} — "
                    + " | ".join(_ACTIONS))
    for label, value in (("query", query), ("category", category),
                         ("near", near)):
        if not isinstance(value, str):
            return _bad(action, f"{label} must be a string")
    query, near = query.strip(), near.strip()
    category = category.strip().lower()
    if action in CATEGORIES:
        if category and _CANONICAL.get(category, category) \
                != action:
            return _bad(action, f"category {category!r} does "
                        f"not match action {action!r}")
        category = action
    if category:
        if category not in _CATEGORIES:
            return _bad(action, f"unknown category {category!r}"
                        " — " + " | ".join(CATEGORIES))
        category = _CANONICAL.get(category, category)
    if isinstance(limit, bool) or not isinstance(limit, int) \
            or not 1 <= limit <= 50:
        return _bad(action, "limit must be an integer 1-50")
    if isinstance(offset, bool) or not isinstance(offset, int) \
            or offset < 0:
        return _bad(action, "offset must be a non-negative "
                    "integer")

    if action in ("status", "home"):
        return {
            "ok": True, "action": action, "source": _SOURCE,
            "categories": list(CATEGORIES),
            "federation_permitted": _federation_permitted(),
            "booking": "not wired (spend gate, separate claim)",
            "unknown_fields": list(_GAPS),
            "note": "search only; rating/price/hours/"
                    "availability are unknown from OSM and are "
                    "never invented",
        }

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
    # guessed from a full page.
    fetch = min(limit + offset + 1, 51)
    try:
        found = provider.search(text, limit=fetch)
    except Exception as exc:  # rung failure, named not faked
        return _bad(action, f"place provider unavailable: {exc}",
                    kind="provider_unavailable")
    rows = []
    dropped = 0
    for candidate in found or ():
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
        "total": len(rows), "total_is_floor": len(rows) >= fetch,
        "has_more": len(rows) > offset + len(page),
        "limit": limit, "offset": offset, "dropped": dropped,
        "source": _SOURCE,
        "rung": rung if isinstance(rung, str) and rung
        else "injected provider",
        "unknown_fields": list(_GAPS),
    }


def format_places_query(result: dict[str, Any]) -> str:
    """One honest text rendering every door can share."""
    if not isinstance(result, dict):
        return "places: unavailable"
    if not result.get("ok"):
        return "places: " + str(
            result.get("error") or "unavailable")
    if result.get("action") in ("status", "home"):
        state = "on" if result.get("federation_permitted") \
            else "off (owner policy)"
        return ("places: food/cafe/hotel/grocery/pharmacy/"
                f"place search via {_SOURCE}; live federation "
                f"{state}; booking not wired; rating/price/"
                "hours/availability unknown from OSM")
    rows = result.get("rows") or []
    if not rows:
        return (f"no {result.get('category', 'place')} results "
                f"for {result.get('search_text', '')!r} "
                f"({result.get('source', _SOURCE)}) — empty "
                "answer, nothing invented")
    lines = [f"{result.get('category', 'place')} near "
             f"{result.get('near') or result.get('query')} "
             f"({result.get('rung', _SOURCE)}):"]
    for row in rows:
        lines.append(
            f"- {row['name']} ({row['kind']}) "
            f"{row['lat']:.5f},{row['lon']:.5f} — rating/price/"
            "hours unknown")
    if result.get("has_more"):
        lines.append(f"…more available (offset "
                     f"{result['offset'] + result['count']})")
    return "\n".join(lines)


def register(registry: Any) -> None:
    """Brain door: one read-only ``places`` tool over places_query.

    Capability is the maximum the tool can exercise —
    ``net.out`` for the policy-permitted OSM federation search,
    exactly as the sports/streaming parity tools declare it.
    There is no audience field in the registry; visibility and
    dispatch ride the caller's capability grant.  Booking-shaped
    actions stay on this same rung so the composition's
    ``spend_gate`` refusal surfaces identically instead of a
    capability denial masking it — no spend path exists here.
    """
    from ..core.policy import Capability

    @registry.register(
        "places",
        description=(
            "Food, hotels and places search over the keyless "
            "OpenStreetMap federation (Nominatim/Overpass). "
            "Plain words: 'restaurants in Lekki', 'hotels in "
            "Lagos', 'pharmacy near Ikeja', 'groceries near "
            "home'. Actions: status/home, search (category "
            "and/or query, near place), or a category action "
            "food|cafe|hotel|grocery|pharmacy|place. Every "
            "result names its source rung; rating, price, "
            "opening hours and availability are unknown from "
            "OSM and stay unknown, never invented. Live search "
            "runs only when owner policy "
            "NM_MAPS_GEOCODE_FEDERATION permits the federation; "
            "policy off answers not_configured by name. "
            "Search only: booking, reserving and ordering "
            "refuse spend_gate (separate claim with the finance "
            "gate and a confirm flow). No silent default city: "
            "a search without query or near refuses."
        ),
        capability=Capability.NET_OUT,
        needs_brain=False,
        read_only=True,
        annotations={"idempotent": True, "open_world": True},
        parameters={
            "action": "str — status|home|search|food|cafe|hotel|"
                      "grocery|pharmacy|place (default status); "
                      "book|reserve|order refuse spend_gate",
            "query": "str — search text, e.g. a place or hotel name",
            "category": "str — food|cafe|hotel|grocery|pharmacy|"
                        "place (aliases like restaurants/hotels "
                        "collapse to the canonical category)",
            "near": "str — place to search in/near, e.g. Lekki; "
                    "no default city is assumed",
            "limit": "int — page size 1-50 (default 10)",
            "offset": "int — paging offset (default 0)",
        },
        examples=["restaurants in Lekki",
                  "hotels in Lagos",
                  "pharmacy near Ikeja",
                  "groceries near Surulere"],
    )
    def places_tool(action: str = "status", query: str = "",
                    category: str = "", near: str = "",
                    limit: int = 10, offset: int = 0,
                    **unknown: Any) -> dict[str, Any]:
        # Unknown arguments refuse by name, mirroring
        # places_query — and ``provider`` in particular is never
        # brain-suppliable: an injected provider would bypass
        # the owner-policy federation gate, so it is an unknown
        # argument here even though the composition accepts it
        # from trusted in-process callers (tests, doors).
        if not isinstance(action, str):
            return places_query(action, query=query,
                                category=category, near=near,
                                limit=limit, offset=offset)
        if unknown:
            return _bad(action.strip().lower() or "status",
                        "unknown argument(s): "
                        + ", ".join(sorted(unknown)))
        return places_query(action, query=query,
                            category=category, near=near,
                            limit=limit, offset=offset)
