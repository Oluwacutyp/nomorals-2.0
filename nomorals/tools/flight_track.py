"""Flight-track tool: live flight tracking for the brain.

Devon asks where a flight is right now the way the owner asks her —
by flight number (``BA249``), callsign (``BAW249``) or hex id
(``4b1814``) — and gets a real live answer from the open ADS-B
feeds, never a schedule. One tool, action-dispatched, over
:mod:`nomorals.travel.tracking`: the organ owns the feed, the
track journal, the map render and the watcher; this module is only
the surface.

``action=track`` follows one flight (position, altitude, speed,
heading, ETA, data age, source) and optionally draws the track
map (``map=true`` writes the PNG under ``<home>/travel/``).
``action=area`` lists live aircraft in a box — explicit bounds,
or ``near=<IATA>`` for a box around an airport. ``action=watch``
arms a watch that pings when the flight lands, diverts, runs late
or vanishes; ``action=unwatch`` drops every watch on that flight,
``action=watches`` lists the armed watches. ``action=status``
fetches the feed once and reports it (live or why not).

A feed that is down or empty is reported in words with the reason
— a position is never invented, never filled from the schedule.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..travel.tracking import (
    FLIGHT_TRACK_JOB,
    FLIGHT_TRACK_SPEC,
    OpenSkyFeed,
    TrackStore,
    aircraft_in_area,
    coords_for_iata,
    render_track_map,
    track_flight,
)
from ..travel.tracking import FlightWatcher as _Watcher

__all__ = ["register", "flight_query", "format_flight_query"]


def _home_of(context: Any) -> str | None:
    settings = (getattr(context, "settings", None)
                if context is not None else None)
    home = (getattr(settings, "home", None)
            if settings is not None else None)
    return str(home) if home else None


def _feed() -> OpenSkyFeed:
    return OpenSkyFeed()


def _watcher(context: Any) -> _Watcher:
    return _Watcher(home=_home_of(context))


def _track_map(out: dict[str, Any], home: str | None,
               destination: str | None) -> dict[str, Any]:
    """Draw the track map for a successful track, when a home exists.

    The organ already journalled the fix into the track store; the
    map is drawn from the journal plus the current position. The
    PNG lands under ``<home>/travel/``; the render hash is the
    determinism receipt. A missing home means no map — the track
    itself still answers.
    """
    if home is None:
        return {}
    try:
        store = TrackStore(home)
        points = store.points(out["callsign"])
        current = {"latitude": out.get("latitude"),
                   "longitude": out.get("longitude")}
        png, digest = render_track_map(
            points, destination=destination or None, current=current)
        path = (Path(home) / "travel"
                / f"track_{out['callsign']}.png")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(png)
        return {"map_path": str(path), "map_hash": digest}
    except Exception as exc:  # noqa: BLE001 - a failed map never kills the track
        return {"map_error": str(exc)}

_QUERY_ACTIONS = ("status", "home", "track", "area", "watch",
                  "unwatch", "watches", "feed")

def _page(rows, limit, offset):
    chunk = rows[offset:offset + limit]
    return {"rows": chunk, "count": len(chunk), "total": len(rows),
            "has_more": offset + len(chunk) < len(rows),
            "limit": limit, "offset": offset}

def flight_query(action="status", *, flight="", destination="",
                 near="", lat_min=None, lon_min=None, lat_max=None,
                 lon_max=None, expect_at=None, map=False,
                 limit=10, offset=0, home=None, feed=None,
                 watcher=None):
    """Composed flight surface over the ADS-B organ — same feed,
    journal, watcher and honesty: live position or named reason,
    never schedule-filled. Validation before any feed/store touch;
    status/home touch nothing; feed probes the live feed once."""
    import math as _math
    import re as _re
    action = (action or "status").lower().strip()
    flight = (flight or "").strip()
    destination = (destination or "").strip().upper()
    near = (near or "").strip().upper()
    base = {"ok": True, "action": action,
            "source": "OpenSky Network (open ADS-B)",
            "advisory": "live ADS-B only, never the schedule; "
                        "a down or empty feed is named, a position "
                        "is never invented"}
    def bad(msg):
        return {**base, "ok": False, "error_kind": "bad_input",
                "error": msg}
    if action not in _QUERY_ACTIONS:
        return bad(f"unknown flight action {action!r} — "
                   + " | ".join(_QUERY_ACTIONS))
    if isinstance(limit, bool) or not isinstance(limit, int) \
            or not 1 <= limit <= 100:
        return bad("limit must be an integer 1-100")
    if isinstance(offset, bool) or not isinstance(offset, int) \
            or offset < 0:
        return bad("offset must be a non-negative integer")
    if action in ("track", "watch", "unwatch") and not _re.fullmatch(
            r"[A-Za-z0-9]{3,10}", flight):
        return bad(f"flight {action} needs flight= (BA249, BAW249 "
                   "or 6-hex id)")
    if destination and not _re.fullmatch(r"[A-Z]{3}", destination):
        return bad("destination must be a 3-letter IATA code")
    if near and not _re.fullmatch(r"[A-Z]{3}", near):
        return bad("near must be a 3-letter IATA code")
    if expect_at is not None and (isinstance(expect_at, bool)
            or not isinstance(expect_at, (int, float))
            or not _math.isfinite(float(expect_at))
            or float(expect_at) < 0):
        return bad("expect_at must be epoch seconds >= 0")
    box = None
    if action == "area":
        if near:
            coords = coords_for_iata(near)
            if coords is None:
                return {**base, "ok": False,
                        "error_kind": "not_found",
                        "error": f"no airport {near!r} in the "
                                 "table, never guessed"}
            lat, lon = coords
            box = (lat - 1.0, lon - 1.0, lat + 1.0, lon + 1.0)
        elif None not in (lat_min, lon_min, lat_max, lon_max):
            vals = (lat_min, lon_min, lat_max, lon_max)
            if any(isinstance(v, bool)
                   or not isinstance(v, (int, float))
                   or not _math.isfinite(float(v)) for v in vals):
                return bad("area bounds must be finite numbers")
            box = tuple(float(v) for v in vals)
            if not (-90 <= box[0] < box[2] <= 90
                    and -180 <= box[1] < box[3] <= 180):
                return bad("area box must satisfy -90<=lat_min<"
                           "lat_max<=90 and -180<=lon_min<"
                           "lon_max<=180")
        else:
            return bad("flight area needs near=<IATA> or "
                       "lat_min/lon_min/lat_max/lon_max")
    if action in ("status", "home"):
        return {**base, "actions": list(_QUERY_ACTIONS),
                "job": FLIGHT_TRACK_JOB, "spec": FLIGHT_TRACK_SPEC}
    try:
        feed = feed if feed is not None else _feed()
        if action == "track":
            store = TrackStore(home) if home else None
            out = track_flight(feed, flight,
                               destination=destination or None,
                               store=store)
            out = {**base, **out, "action": "track"}
            if not out.get("ok"):
                reason = str(out.get("reason") or "no live position")
                kind = ("not_found" if "no live position" in reason
                        else "upstream")
                out.update(error_kind=kind, error=reason)
            elif map:
                out.update(_track_map(out, home,
                                      destination or None))
            return out
        if action == "area":
            states, meta = feed.fetch(box)
            if meta.get("error"):
                return {**base, "ok": False, "box": list(box),
                        "error_kind": "upstream",
                        "error": str(meta["error"]), "meta": meta}
            found = aircraft_in_area(states, box)
            rows = [st.to_dict() for st in found]
            return {**base, "box": list(box),
                    "aircraft": _page(rows, limit, offset),
                    "meta": meta}
        if action == "feed":
            _states, meta = feed.fetch()
            if meta.get("error"):
                return {**base, "ok": False,
                        "error_kind": "upstream",
                        "error": str(meta["error"]), "meta": meta,
                        "job": FLIGHT_TRACK_JOB,
                        "spec": FLIGHT_TRACK_SPEC}
            return {**base, "meta": meta, "job": FLIGHT_TRACK_JOB,
                    "spec": FLIGHT_TRACK_SPEC}
        # watch / unwatch / watches need the durable watcher.
        if watcher is None:
            if not home:
                return {**base, "ok": False,
                        "error_kind": "unavailable",
                        "error": "flight watches need a home store"}
            watcher = _Watcher(home=home)
        if action == "watch":
            watch = watcher.watch(
                flight, destination=destination,
                expect_at=float(expect_at) if expect_at else 0.0)
            return {**base, "watch": watch.to_dict()}
        if action == "unwatch":
            query = flight.upper()
            removed = 0
            for watch in watcher.list_watches(active_only=False):
                if watch.flight == query:
                    removed += int(watcher.unwatch(watch.id))
            return {**base, "flight": query, "removed": removed}
        rows = [w.to_dict() for w in watcher.list_watches()]
        return {**base, "watches": _page(rows, limit, offset)}
    except ValueError as exc:
        return bad(str(exc))
    except Exception as exc:  # noqa: BLE001 - named upstream
        return {**base, "ok": False, "error_kind": "upstream",
                "error": str(exc)[:400]}

def format_flight_query(out):
    """Plain-words rendering for TG/WA parity."""
    if out.get("action") in ("status", "home") and out.get("actions"):
        return ("Flight: " + " | ".join(out["actions"])
                + f"\n{out['advisory']}")
    if not out.get("ok"):
        return str(out.get("error") or out.get("reason")
                   or "flight failed")
    if out.get("action") == "track":
        return (f"{out.get('callsign') or out.get('flight')} "
                f"{out.get('latitude')}, {out.get('longitude')} "
                f"alt {out.get('altitude_m')}m "
                f"({out.get('freshness')}, {out.get('source')})")
    for key in ("aircraft", "watches"):
        page = out.get(key)
        if isinstance(page, dict):
            rows = page.get("rows") or []
            head = (f"flight {out.get('action')} "
                    f"({page.get('count')} of {page.get('total')}):")
            return "\n".join([head, *(str(r) for r in rows)])
    if out.get("watch"):
        return f"watching {out['watch']}"
    if "removed" in out:
        return f"removed {out['removed']} watch(es) on {out['flight']}"
    return f"flight {out.get('action')} ok ({out.get('source')})"


def register(registry: Any) -> None:
    """Attach the ``flight_track`` tool."""
    context = registry.context

    @registry.register(
        "flight_track",
        description=(
            "Live flight tracking: where a flight is RIGHT NOW — "
            "position, altitude, speed, heading, ETA — from the open "
            "ADS-B feeds, never the schedule. action=track follows "
            "one flight (flight=BA249, or a callsign BAW249, or a "
            "6-hex id 4b1814; destination=<IATA> adds the leg; "
            "map=true also draws the track map PNG under "
            "<home>/travel/). action=area lists live aircraft in a "
            "box (lat_min/lon_min/lat_max/lon_max, or near=<IATA> "
            "for a box around an airport). action=watch arms a watch "
            "that pings when the flight lands, diverts, runs late or "
            "vanishes (flight, destination=<IATA>, "
            "expect_at=<epoch seconds>); action=unwatch drops every "
            "watch on a flight; action=watches lists armed watches. "
            "action=status fetches the feed once and reports it. A "
            "down or empty feed is reported in words with the reason "
            "— a position is never invented."
        ),
        capability=Capability.NET_OUT,
    )
    def flight_track_tool(action: str = "track",
                          flight: str = "",
                          destination: str = "",
                          map: bool = False,
                          lat_min: float | None = None,
                          lon_min: float | None = None,
                          lat_max: float | None = None,
                          lon_max: float | None = None,
                          near: str = "",
                          expect_at: float | None = None,
                          limit: int = 25) -> dict[str, Any]:
        verb = (action or "track").strip().lower()
        # Brain-tool status probes the feed (legacy); query
        # status/home is the no-network catalogue.
        out = flight_query(
            "feed" if verb == "status" else verb, flight=flight,
            destination=destination, near=near, lat_min=lat_min,
            lon_min=lon_min, lat_max=lat_max, lon_max=lon_max,
            expect_at=expect_at, map=map, limit=min(limit, 100),
            home=_home_of(context))
        if out.get("error_kind") == "bad_input":
            raise ValueError(out["error"])
        if verb == "area" and isinstance(out.get("aircraft"), dict):
            page = out["aircraft"]
            out = {**out, "aircraft": page["rows"],
                   "count": page["total"]}
        if verb == "watches" and isinstance(out.get("watches"), dict):
            out = {**out, "watches": out["watches"]["rows"]}
        if verb == "status":
            out = {**out, "action": "status"}
        return out
