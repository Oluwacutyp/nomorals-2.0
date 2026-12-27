"""places — food / hotels / places query composition (6b).

The missing life-services organ: ONE composed query surface,
local-first over the Atlas gazetteer, then over the keyless
OpenStreetMap federation that already exists behind the maps
gazetteer (Nominatim, then Overpass —
``nomorals.maps.providers.LiveGeocodeProvider``), wired as the
``places`` brain tool (see :func:`register`).  No new network
code, no credentials, no spend: this module composes category
searches (restaurants, hotels, groceries, general places),
validates before any provider/gazetteer touch, pages inside a
declared window, names its source rung, and names what OSM
does not know (rating / price / hours / availability stay
``unknown`` — never invented, never dressed as checked).

Local-first (gazetteer slice): before any federation touch, a
search reads the local Atlas gazetteer
(``nomorals.maps.gazetteer``) over the installed packs — the
same index ``/map find`` reads, digest-current packs only,
never built inline.  A named query matches indexed POI/place
names (kind-filtered when a category is given,
distance-scoped when ``near`` resolves locally); a category +
``near`` search resolves the near place locally and reads the
nearest indexed POIs of that kind within a stated radius.  A
local hit answers offline with its rung named and no network
touched — including when federation policy is off.  A local
miss (no packs, index not current, no match) falls through to
the federation path exactly as before, and the miss state is
named in the refusal when policy keeps the federation off.
The owner's personal marks and MapReceipt minting need a
context this composition does not carry; both stay residuals,
never faked here.

Honesty rules, mirroring the parity-wave query compositions
(weather/travel/map):

* garbage refuses structured (``bad_input``) before the
  provider or gazetteer is touched — bool/non-int
  limit/offset, unknown action or category, non-string or
  over-long query/near, unknown kwargs; refusal echoes are
  bounded;
* paging is honest inside a declared window: the provider
  seam answers one bounded fetch, so ``offset + limit`` may
  not exceed ``MAX_WINDOW`` (50) — past it the query refuses
  by name instead of returning a short/empty page with
  ``has_more=False`` for rows that exist but are unreachable
  through this seam; narrow the query/near instead.  Inside
  the window one probe row past the page measures
  ``has_more``, and ``total_is_floor`` names a fetch that hit
  the cap (dropped rows can eat the probe).  The local rung
  pages inside the same declared window;
* provider/gazetteer materialization is bounded: at most the
  fetched window of candidates is iterated, however many the
  rung yields, and row name/kind text is length-capped;
* the live federation runs only when owner policy permits
  (``NM_MAPS_GEOCODE_FEDERATION``), exactly as the gazetteer
  gates it; policy off answers ``not_configured`` by name
  (naming the local miss too) instead of silently reaching
  the network or faking rows — but a local gazetteer hit is
  not the federation: it answers offline, rung named,
  whatever the policy says.  The ``provider=``/``gazetteer=``
  seams exist for tests/fixtures only — the registered brain
  door never passes them, so no wired surface can bypass the
  policy gate or fake the local rung;
* provider failure is ``provider_unavailable`` with the rung
  error named (bounded); a gazetteer failure is named in the
  fall-through, never fatal and never faked; an empty answer
  is an empty answer, not a success dressed with invented
  places;
* booking / ordering / reserving are NOT this slice: they
  refuse ``spend_gate`` by name (a separate claim with the
  finance capability gate and confirm flow);
* ``status``/``home`` touch nothing — no provider construction
  that opens a socket, no gazetteer, no store.

Doors delegate to this composition so every door answers
identically by construction: the HTTP door
(``GET /v1/devon/places``), the brain tool registered below,
the CLI door ``nm places``
(``nomorals.cmdline.commands.places``), and the chat verbs
``/places`` / ``/food`` / ``/hotels`` (owner-only, like
``/weather``).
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
_LOCAL_SOURCE = "local Atlas gazetteer (installed packs)"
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
_MAX_NOTE = 400        # local-rung note echo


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
    candidates = itertools.islice(
        getattr(result, "candidates", ()) or (), 8)
    for candidate in candidates:
        if getattr(candidate, "matched_as", "") not in (
                "exact", "prefix"):
            continue
        name = getattr(candidate, "name", None)
        if not isinstance(name, str) or not name.strip():
            continue
        if _coord(getattr(candidate, "lat", None), 90.0) \
                is None \
                or _coord(getattr(candidate, "lon", None),
                          180.0) is None:
            continue
        return candidate
    return None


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


def _kind_of(candidate: Any) -> str:
    kind = getattr(candidate, "kind", "")
    return kind.strip().lower() if isinstance(kind, str) else ""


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
        candidates = list(itertools.islice(
            getattr(result, "candidates", ()) or (), fetch))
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
                f"{_capped(anchor.name, _MAX_NAME)} (local anchor)")
        for candidate in candidates:
            if kinds is not None and _kind_of(candidate) \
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
                row["pack_id"] = _capped(pack_id, _MAX_KIND)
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
        candidates = list(itertools.islice(
            getattr(result, "candidates", ()) or (),
            _LOCAL_REVERSE_LIMIT))
        total_is_floor = len(candidates) >= _LOCAL_REVERSE_LIMIT
        radius_note = (
            f"within {int(_LOCAL_RADIUS_KM)} km of "
            f"{_capped(anchor.name, _MAX_NAME)} (local anchor)")
        for candidate in candidates:
            if kinds is not None and _kind_of(candidate) \
                    not in kinds:
                continue
            distance = getattr(candidate, "distance_km", None)
            if isinstance(distance, bool) or not isinstance(
                    distance, (int, float)) \
                    or not math.isfinite(float(distance)) \
                    or not 0 <= float(distance) \
                    <= _LOCAL_RADIUS_KM:
                continue
            row = _row(candidate, category or "place")
            if row is None:
                dropped += 1
                continue
            row["distance_km"] = round(float(distance), 2)
            pack_id = getattr(candidate, "pack_id", "")
            if isinstance(pack_id, str) and pack_id:
                row["pack_id"] = _capped(pack_id, _MAX_KIND)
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
        "max_window": MAX_WINDOW,
        "source": _LOCAL_SOURCE, "rung": "local gazetteer",
        "posture": "local",
        "note": _capped("; ".join(notes), _MAX_NOTE),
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
    actions (``food``/``hotel``/…, aliases like ``restaurant``
    included) are shorthand for ``search`` with that category.
    ``near`` scopes the search text ("restaurant in Lekki");
    with neither query nor near there is nothing honest to
    search for, so it refuses instead of defaulting to some
    other city.  Paging stays inside ``MAX_WINDOW``.  Unless
    a ``provider=`` is injected (tests/fixtures), the local
    Atlas gazetteer is searched first and a hit answers
    offline; ``gazetteer=`` is the matching test seam for
    that rung.  Neither seam is door-suppliable.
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
            "local_gazetteer": "searched first over the "
                               "installed Atlas packs "
                               "(offline, digest-current "
                               "index only, never built "
                               "inline)",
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
        local_miss = _capped(local_miss, _MAX_NOTE)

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
    # guessed from a full page.  Iteration is capped at the
    # fetch window however much the provider yields.
    fetch = offset + limit + 1
    try:
        found = provider.search(text, limit=fetch)
        candidates = list(itertools.islice(found or (), fetch))
    except Exception as exc:  # rung failure, named not faked
        return _bad(action, "place provider unavailable: "
                    + _capped(str(exc), _MAX_ERROR)
                    + (f"; {local_miss}" if local_miss else ""),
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
        "posture": "federated",
        "note": local_miss,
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
                "place search, local Atlas gazetteer first "
                f"(offline), then {_SOURCE}; live federation "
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
        distance = row.get("distance_km")
        away = f", {float(distance):.1f} km away" if (
            isinstance(distance, (int, float))
            and not isinstance(distance, bool)
            and math.isfinite(float(distance))
            and float(distance) >= 0) else ""
        lines.append(
            f"- {_capped(name, _MAX_NAME)} ({kind}) "
            f"{lat:.5f},{lon:.5f}{away} — "
            "rating/price/hours unknown")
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
    note = _text(result.get("note"))
    if note:
        out.append(_capped(note, _MAX_NOTE))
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
    """Brain door: one read-only ``places`` tool over places_query.

    Capability is the maximum the tool can exercise —
    ``net.out`` for the policy-permitted OSM federation search,
    exactly as the sports/streaming parity tools declare it.
    There is no audience field in the registry; visibility and
    dispatch ride the caller's capability grant.  Booking-shaped
    actions stay on this same rung so the composition's
    ``spend_gate`` refusal surfaces identically instead of a
    capability denial masking it — no spend path exists here.
    No ``provider``/``gazetteer`` parameter is exposed, so the
    owner-policy federation gate and the real local rung inside
    places_query always apply.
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
            "food|cafe|hotel|grocery|pharmacy|place (aliases "
            "like restaurant/hotels collapse to the canonical "
            "category); paging inside a declared 50-row window "
            "(offset+limit <= 50). Every result names its "
            "source rung; rating, price, opening hours and "
            "availability are unknown from OSM and stay "
            "unknown, never invented. A local gazetteer hit "
            "answers offline whatever the policy; live search "
            "runs only when owner policy "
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
        },
                  "schema_handler": {"opaque_reason": "unknown-argument rejection only: extra keys are refused by name, never consumed or forwarded"}},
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
            "offset": "int — paging offset (default 0); "
                      "offset+limit <= 50",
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
        if unknown:
            names = sorted(_echo(name) for name in unknown)
            shown = ", ".join(names[:8])
            if len(names) > 8:
                shown += f", … (+{len(names) - 8} more)"
            result = _bad(
                action.strip().lower() or "status"
                if isinstance(action, str) else "",
                "unknown argument(s): " + shown)
        else:
            result = places_query(action, query=query,
                                  category=category, near=near,
                                  limit=limit, offset=offset)
        # The composition's own fresh dict, with the shared
        # text rendering attached — identical payload to every
        # other door, plus ``text`` for brain consumers.
        result["text"] = format_places_query(result)
        return result
