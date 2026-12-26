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

Local-first (gazetteer slice): before any federation touch, a
search reads the local Atlas gazetteer
(``nomorals.maps.gazetteer``) over the installed packs — the
same index ``/map find`` reads, digest-current packs only, never
built inline.  A named query matches indexed POI/place names
(kind-filtered when a category is given, distance-scoped when
``near`` resolves locally); a category + ``near`` search
resolves the near place locally and reads the nearest indexed
POIs of that kind within a stated radius.  A local hit answers
offline with its rung named and no network touched — including
when federation policy is off.  A local miss (no packs, index
not current, no match) falls through to the federation path
exactly as before, and the miss state is named in the refusal
when policy keeps the federation off.  The owner's personal
marks and MapReceipt minting need a context this composition
does not carry; both stay residuals, never faked here.

Honesty rules, mirroring the parity-wave query compositions
(weather/travel/map):

* garbage refuses structured (``bad_input``) before the provider
  is touched — bool/non-int limit/offset, unknown action or
  category, non-string query/near, unknown kwargs;
* the live federation runs only when owner policy permits
  (``NM_MAPS_GEOCODE_FEDERATION``), exactly as the gazetteer
  gates it; policy off answers ``not_configured`` by name
  instead of silently reaching the network or faking rows —
  but a local gazetteer hit is not the federation: it answers
  offline, rung named, whatever the policy says;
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
_LOCAL_SOURCE = "local Atlas gazetteer (installed packs)"
_GAPS = ("rating", "price", "opening_hours", "availability")

# Indexed POI kinds (the pack poi layer's class/subclass) that
# honestly answer each category.  Conservative by design: a
# kind outside the set is a local miss that falls through to
# the federation, never a row dressed as the category.
_LOCAL_KINDS: dict[str, frozenset] = {
    "food": frozenset({"restaurant", "fast_food", "food_court"}),
    "cafe": frozenset({"cafe", "coffee"}),
    "hotel": frozenset({"hotel", "hostel", "guest_house",
                        "lodging", "motel"}),
    "grocery": frozenset({"supermarket", "grocery",
                          "convenience"}),
    "pharmacy": frozenset({"pharmacy", "chemist"}),
}
# Category + near reads nearest indexed POIs inside this stated
# radius of the locally resolved near place; a named query with
# near keeps hits inside the wider anchor radius.
_LOCAL_RADIUS_KM = 25.0
_LOCAL_ANCHOR_RADIUS_KM = 50.0
# Reverse candidates fetched before kind/radius filtering; a
# full fetch makes the local total a floor, named as such.
_LOCAL_REVERSE_LIMIT = 500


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


def _default_gazetteer() -> tuple[Any, Any, str]:
    """(gazetteer, shelf, note) over the installed packs.

    Mirrors the /map surface's assembly without a context:
    ``NM_MAPS_PACKS_DIR`` when configured, else
    ``~/.nomorals/maps/packs`` (the MapAgent no-home fallback).
    The shelf is the loadable packs, so only digest-current
    index rows ever serve; corrupt packs and a non-current
    index are named in the note, never silently skipped.
    Read-only: the index is never built inline here.
    """
    from pathlib import Path

    from ..maps.gazetteer import Gazetteer, index_status_line
    from ..maps.manifest import PackError, load_manifest
    from ..maps.settings import map_settings

    configured = map_settings().packs_dir
    root = Path(configured).expanduser() if configured else \
        Path.home() / ".nomorals" / "maps" / "packs"
    shelf: list = []
    corrupt = 0
    if root.is_dir():
        for entry in sorted(root.iterdir()):
            if not entry.is_dir():
                continue
            try:
                shelf.append((entry, load_manifest(entry)))
            except PackError:
                corrupt += 1
    if not shelf:
        note = ("no map packs installed — the local gazetteer "
                "indexes installed packs only, and the shelf "
                "is empty")
        if corrupt:
            note += f" ({corrupt} unreadable pack(s) skipped)"
        return None, shelf, note
    gazetteer = Gazetteer(root)
    notes = []
    line = index_status_line(gazetteer.index_status(shelf))
    if line:
        notes.append(line)
    if corrupt:
        notes.append(f"{corrupt} unreadable pack(s) skipped")
    return gazetteer, shelf, "; ".join(notes)


def _distance_km(lat1: float, lon1: float,
                 lat2: float, lon2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) \
        * math.cos(phi2) * math.sin(dlmb / 2) ** 2
    return 6371.0 * 2 * math.asin(min(1.0, math.sqrt(a)))


def _local_anchor(gazetteer: Any, shelf: Any,
                  near: str) -> Any:
    """The near place as the local index knows it, or None.

    Only an exact/prefix top match anchors a search — a bare
    substring hit is a different place wearing the name, and
    scoping rows to it would mislead."""
    result = gazetteer.search(near, limit=8, packs=shelf)
    for candidate in getattr(result, "candidates", ()) or ():
        if getattr(candidate, "matched_as", "") in (
                "exact", "prefix"):
            return candidate
    return None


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


def _local_search(gazetteer: Any, shelf: Any, note: str, *,
                  action: str, query: str, category: str,
                  near: str, limit: int,
                  offset: int) -> tuple[dict[str, Any] | None, str]:
    """One local-gazetteer answer, or (None, miss-note).

    Named query: indexed name match, kind-filtered for a
    category, distance-scoped to the near anchor when given.
    Category + near with no query: nearest indexed POIs of
    that kind inside the stated radius of the anchor.  A miss
    is honest and named; the caller falls through."""
    kinds = _LOCAL_KINDS.get(category)
    fetch = min(limit + offset + 1, 51)
    rows: list[dict[str, Any]] = []
    dropped = 0
    total_is_floor = False
    radius_note = ""
    if query:
        result = gazetteer.search(query, limit=fetch,
                                  packs=shelf)
        candidates = list(
            getattr(result, "candidates", ()) or ())
        total_is_floor = len(candidates) >= fetch
        anchor = None
        if near:
            anchor = _local_anchor(gazetteer, shelf, near)
            if anchor is None:
                return None, (
                    f"near place {near!r} is not in the local "
                    "Atlas index, so local hits cannot be "
                    "scoped to it")
            radius_note = (
                f"within {int(_LOCAL_ANCHOR_RADIUS_KM)} km of "
                f"{anchor.name} (local anchor)")
        for candidate in candidates:
            if kinds is not None and str(
                    getattr(candidate, "kind", "")).lower() \
                    not in kinds:
                continue
            row = _row(candidate, category or "place")
            if row is None:
                dropped += 1
                continue
            if anchor is not None:
                distance = _distance_km(
                    anchor.lat, anchor.lon,
                    row["lat"], row["lon"])
                if distance > _LOCAL_ANCHOR_RADIUS_KM:
                    continue
                row["distance_km"] = round(distance, 2)
            pack_id = getattr(candidate, "pack_id", "")
            if isinstance(pack_id, str) and pack_id:
                row["pack_id"] = pack_id
            rows.append(row)
        if not rows:
            return None, (
                f"no local Atlas match for {query!r}"
                + (f" as {category}" if kinds is not None
                   else ""))
    else:
        anchor = _local_anchor(gazetteer, shelf, near)
        if anchor is None:
            return None, (
                f"near place {near!r} is not in the local "
                "Atlas index")
        result = gazetteer.reverse(
            anchor.lat, anchor.lon,
            limit=_LOCAL_REVERSE_LIMIT, packs=shelf)
        candidates = list(
            getattr(result, "candidates", ()) or ())
        total_is_floor = len(candidates) >= _LOCAL_REVERSE_LIMIT
        radius_note = (
            f"within {int(_LOCAL_RADIUS_KM)} km of "
            f"{anchor.name} (local anchor)")
        for candidate in candidates:
            if kinds is not None and str(
                    getattr(candidate, "kind", "")).lower() \
                    not in kinds:
                continue
            distance = getattr(candidate, "distance_km", None)
            if isinstance(distance, bool) or not isinstance(
                    distance, (int, float)) \
                    or not math.isfinite(float(distance)) \
                    or float(distance) > _LOCAL_RADIUS_KM:
                continue
            row = _row(candidate, category or "place")
            if row is None:
                dropped += 1
                continue
            row["distance_km"] = round(float(distance), 2)
            pack_id = getattr(candidate, "pack_id", "")
            if isinstance(pack_id, str) and pack_id:
                row["pack_id"] = pack_id
            rows.append(row)
        rows.sort(key=lambda r: (r["distance_km"],
                                 r["name"].casefold()))
        if not rows:
            return None, (
                f"no indexed {category or 'place'} POIs "
                f"{radius_note} in the local Atlas index")
    page = rows[offset:offset + limit]
    notes = [part for part in (radius_note, note) if part]
    return {
        "ok": True, "action": action, "category": category
        or "place", "query": query, "near": near,
        "search_text": query or near, "rows": page,
        "count": len(page), "total": len(rows),
        "total_is_floor": total_is_floor,
        "has_more": len(rows) > offset + len(page),
        "limit": limit, "offset": offset, "dropped": dropped,
        "source": _LOCAL_SOURCE, "rung": "local gazetteer",
        "posture": "local",
        "note": "; ".join(notes),
        "unknown_fields": list(_GAPS),
    }, ""


def places_query(action: str = "status", *, query: str = "",
                 category: str = "", near: str = "",
                 limit: int = 10, offset: int = 0,
                 provider: Any = None,
                 gazetteer: Any = None,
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
            "local_gazetteer": "searched first over the "
                               "installed Atlas packs "
                               "(offline, digest-current "
                               "index only, never built "
                               "inline)",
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

    # Local-first: the installed-packs gazetteer answers
    # offline before any federation touch.  An injected
    # provider is a trusted caller choosing its rung, so the
    # local rung is skipped exactly as before; an injected
    # gazetteer is the same trusted seam for tests/doors and
    # is never brain/HTTP/CLI/chat-suppliable.
    local_miss = ""
    if provider is None:
        try:
            if gazetteer is not None:
                local, shelf, note = gazetteer, None, ""
            else:
                local, shelf, note = _default_gazetteer()
            if local is None:
                local_miss = note
            else:
                answer, local_miss = _local_search(
                    local, shelf, note, action=action,
                    query=query, category=category, near=near,
                    limit=limit, offset=offset)
                if answer is not None:
                    return answer
                if note:
                    local_miss = "; ".join(
                        part for part in (local_miss, note)
                        if part)
        except Exception as exc:  # local failure, named
            local_miss = (
                "local gazetteer unavailable: "
                f"{type(exc).__name__}: {exc}")

    if provider is None:
        if not _federation_permitted():
            return _bad(
                action,
                "live place search is off: owner policy "
                "NM_MAPS_GEOCODE_FEDERATION does not permit "
                "the OpenStreetMap federation"
                + (f"; {local_miss}" if local_miss else ""),
                kind="not_configured")
        provider = _default_provider()

    # Probe one past the page so has_more is measured, not
    # guessed from a full page.
    fetch = min(limit + offset + 1, 51)
    try:
        found = provider.search(text, limit=fetch)
    except Exception as exc:  # rung failure, named not faked
        return _bad(action, f"place provider unavailable: {exc}"
                    + (f"; {local_miss}" if local_miss else ""),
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
        "posture": "federated",
        "note": local_miss,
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
                "place search, local Atlas gazetteer first "
                f"(offline), then {_SOURCE}; live federation "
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
        distance = row.get("distance_km")
        away = f", {distance:.1f} km away" if isinstance(
            distance, (int, float)) else ""
        lines.append(
            f"- {row['name']} ({row['kind']}) "
            f"{row['lat']:.5f},{row['lon']:.5f}{away} — "
            "rating/price/hours unknown")
    if result.get("note"):
        lines.append(str(result["note"]))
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
            "Food, hotels and places search, local-first over "
            "the installed Atlas packs gazetteer (offline), "
            "then the keyless OpenStreetMap federation "
            "(Nominatim/Overpass). "
            "Plain words: 'restaurants in Lekki', 'hotels in "
            "Lagos', 'pharmacy near Ikeja', 'groceries near "
            "home'. Actions: status/home, search (category "
            "and/or query, near place), or a category action "
            "food|cafe|hotel|grocery|pharmacy|place. Every "
            "result names its source rung; rating, price, "
            "opening hours and availability are unknown from "
            "OSM and stay unknown, never invented. A local "
            "gazetteer hit answers offline whatever the policy; "
            "live search runs only when owner policy "
            "NM_MAPS_GEOCODE_FEDERATION permits the federation, "
            "and policy off with no local hit answers "
            "not_configured naming both states. "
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
        # places_query — and ``provider``/``gazetteer`` in
        # particular are never brain-suppliable: an injected
        # provider would bypass the owner-policy federation
        # gate and an injected gazetteer would fake the local
        # rung, so both are unknown arguments here even though
        # the composition accepts them from trusted in-process
        # callers (tests, doors).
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
