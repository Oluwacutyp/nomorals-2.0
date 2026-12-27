"""location — the consent-gated location organ as an agent tool.

Devon manages her own fences, reminders and live shares through
her tool loop instead of only through ``/map fence`` / ``/map
share``.  One tool, action-dispatched, over
:mod:`nomorals.location.control`: the organ owns consent, fences,
triggers, reminders and the live-share broker; this module is
only the surface.

The organ never tracks: every ``pin`` evaluation takes a location
the owner *supplied*, consent is opt-in per scope and re-checked
at evaluation time, and nothing here polls GPS.  Adding a fence
grants the ``geofence`` scope (mirroring ``/map fence``); a
reminder grants ``reminders``.  Live shares ride the same
``NM_MAPS_LIVE_SHARE`` gate as ``/map share``, and the share
ceiling is ``NM_LOCATION_MAX_SHARE_S`` (``0`` = unlimited).
"""

from __future__ import annotations

from typing import Any

from ..core.errors import ToolError
from ..core.policy import Capability

__all__ = ["register", "location_query", "format_location_query"]


def _latlon(text: str) -> tuple[float, float]:
    try:
        lat_s, lon_s = str(text).split(",", 1)
        lat, lon = float(lat_s), float(lon_s)
    except (ValueError, AttributeError):
        raise ToolError(
            "location needs lat,lon (e.g. 6.5244,3.3792), got "
            + repr(text))
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        raise ToolError("coordinates out of range: " + repr(text))
    return lat, lon


def register(registry: Any) -> None:
    @registry.register(
        "location",
        description=(
            "Consent-gated location primitives — never tracking: "
            "every pin is a location the owner supplied. action: "
            "status | consent (grant|revoke|list, scope=geofence|"
            "reminders|live-share) | fence (add circle|polygon, "
            "list, remove) | remind (add, list, remove, rearm) | "
            "pin (lat,lon -> fence events + fired reminders) | "
            "share (start|stop|status|decisions). Adding a fence "
            "grants geofence consent; a reminder grants reminders."
        ),
        capability="location.manage",
        parameters={
            "action": "str — status|consent|fence|remind|pin|share",
            "sub": "str — sub-verb",
            "scope": "str — consent scope",
            "point": "str — lat,lon",
            "person": "str — pin owner label",
            "root": "str — store root override",
            "chat": "str — share chat target",
            "fence": "str — fence reference",
            "fire_on": "str — reminder trigger",
            "id": "str — fence/reminder id",
            "label": "str — fence label",
            "limit": "int — row limit",
            "message": "str — reminder message",
            "minutes": "int — share duration",
            "precision": "str — share precision",
            "ref": "str — reference",
            "shape": "str — fence shape",
        },
        annotations={"destructive": False, "idempotent": False,
                     "read_only": False, "open_world": False},
        examples=[
            "location(action=\"status\")",
            "location(action=\"fence\", sub=\"add\", shape=\"circle\", "
            "point=\"6.5244,3.3792\", radius_m=500, label=\"home\")",
            "location(action=\"pin\", point=\"6.5244,3.3792\")",
            "location(action=\"share\", sub=\"start\", chat=\"telegram:1\", "
            "minutes=60, precision=\"neighborhood\")",
        ],
    )
    def location(action: str = "status", **kw: Any) -> dict[str, Any]:
        from ..location.control import control_location

        verb = (action or "status").lower()
        root = kw.get("root")
        person = str(kw.get("person", "owner") or "owner")

        def run(tail: str) -> dict[str, Any]:
            text = control_location(
                tail, root=root, person_id=person) if root else \
                control_location(tail, person_id=person)
            return {"text": text}

        if verb == "status":
            return run("")
        if verb == "consent":
            sub = str(kw.get("sub", "") or "").lower()
            scope = str(kw.get("scope", "") or "")
            if sub in ("grant", "revoke") and scope:
                return run(f"consent {sub} {scope}")
            return run("consent")
        if verb == "fence":
            sub = str(kw.get("sub", "") or "").lower()
            if sub == "list":
                return run("fence list")
            if sub == "remove":
                ref = str(kw.get("id", "") or kw.get("ref", ""))
                if not ref:
                    raise ToolError("location fence remove needs id=")
                return run(f"fence remove {ref}")
            if sub == "add":
                shape = str(kw.get("shape", "") or "").lower()
                label = str(kw.get("label", "") or "fence")
                if shape == "circle":
                    lat, lon = _latlon(str(kw.get("point", "")))
                    try:
                        radius = float(kw.get("radius_m", 0))
                    except (TypeError, ValueError):
                        raise ToolError(
                            "location fence add circle needs radius_m=")
                    return run(f"fence add circle {lat},{lon} "
                               f"{radius:g} {label}")
                if shape == "polygon":
                    points = str(kw.get("points", ""))
                    if not points:
                        raise ToolError(
                            "location fence add polygon needs points= "
                            "(<lat,lon>;<lat,lon>;…)")
                    return run(f"fence add polygon {points} {label}")
                raise ToolError(
                    "location fence add needs shape=circle|polygon")
            raise ToolError(
                "location fence sub must be add | list | remove")
        if verb == "remind":
            sub = str(kw.get("sub", "") or "").lower()
            if sub in ("list", "reminders"):
                return run("reminders")
            if sub == "remove":
                ref = str(kw.get("id", "") or "")
                if not ref:
                    raise ToolError("location remind remove needs id=")
                return run(f"unremind {ref}")
            if sub == "rearm":
                ref = str(kw.get("id", "") or "")
                if not ref:
                    raise ToolError("location remind rearm needs id=")
                return run(f"rearm {ref}")
            if sub == "add":
                fence = str(kw.get("fence", "") or "")
                fire_on = str(kw.get("fire_on", "enter") or "enter")
                message = str(kw.get("message", "") or "")
                if not fence or not message:
                    raise ToolError(
                        "location remind add needs fence= and message=")
                return run(f"remind {fence} {fire_on} {message}")
            raise ToolError(
                "location remind sub must be add | list | remove | "
                "rearm")
        if verb == "pin":
            lat, lon = _latlon(str(kw.get("point", "")))
            return run(f"pin {lat},{lon}")
        if verb == "share":
            sub = str(kw.get("sub", "") or "").lower()
            if sub == "status":
                return run("share status")
            if sub == "decisions":
                limit = kw.get("limit", 20)
                return run(f"share decisions {int(limit)}")
            if sub == "stop":
                ref = str(kw.get("id", "") or "")
                return run(f"share stop {ref}".strip())
            if sub == "start":
                chat = str(kw.get("chat", "") or "")
                minutes = kw.get("minutes")
                precision = str(kw.get("precision", "exact") or "exact")
                if not chat or minutes is None:
                    raise ToolError(
                        "location share start needs chat= and minutes=")
                return run(f"share start {chat} {float(minutes):g} "
                           f"{precision}")
            raise ToolError(
                "location share sub must be start | stop | status | "
                "decisions")
        raise ToolError(
            "unknown location action " + repr(action) + " — status | "
            "consent | fence | remind | pin | share")


# -- Wave 133: composed query surface over the location organ -------
_QUERY_ACTIONS = ("status", "home", "scopes", "precisions", "consent",
                  "grant", "revoke", "fences", "fence_add",
                  "fence_remove", "reminders", "remind", "unremind",
                  "rearm", "pin", "share", "share_start", "share_stop",
                  "share_decisions")
_QUERY_READS = ("status", "home", "scopes", "precisions", "consent",
                "fences", "reminders", "share", "share_decisions")
_QUERY_SOURCE = ("Devon location organ (consent-gated fences/"
                 "reminders/live-share broker, owner-supplied pins, "
                 "never tracking)")
_SCOPE_NOTES = {
    "geofence": "evaluate supplied pins against saved fences",
    "reminders": "fire place reminders on fence enter/exit",
    "live-share": "open live shares of supplied updates",
}
_PRECISION_NOTES = {
    "exact": "recipients see the supplied position as-is",
    "neighborhood": "coarsened to ~1.1 km for recipients",
    "city": "coarsened to ~11 km for recipients",
}
_LIST_KEYS = {"consent": "consent", "fences": "fences",
              "reminders": "reminders", "share": "shares",
              "share_decisions": "decisions"}


def _qbad(msg: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": "bad_input", "error": msg,
            "source": _QUERY_SOURCE}


def _qerr(kind: str, msg: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": msg[:400],
            "source": _QUERY_SOURCE}


def _qpage(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _run_control(tail: str, root: Any = None,
                 person: str = "owner") -> str:
    """Delegate to the one organ path — no second store."""
    from ..location.control import control_location

    if root:
        return control_location(tail, root=root, person_id=person)
    return control_location(tail, person_id=person)


def _qnumber(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") \
        else None


def _qpoint(value: Any) -> tuple[float, float] | None:
    if isinstance(value, dict):
        value = (value.get("lat"), value.get("lon"))
    if isinstance(value, (list, tuple)) and len(value) == 2:
        lat, lon = _qnumber(value[0]), _qnumber(value[1])
    elif isinstance(value, str) and "," in value:
        lat_s, lon_s = value.split(",", 1)
        lat, lon = _qnumber(lat_s.strip()), _qnumber(lon_s.strip())
    else:
        return None
    if lat is None or lon is None:
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None
    return lat, lon


def _qtoken(value: Any) -> str:
    text = str(value or "").strip()
    return text if text and not any(c.isspace() for c in text) else ""


def _classify(action: str, text: str) -> str | None:
    """Honest error kind for an organ sentence, or None on success.

    Action-aware: an empty list ("no fences yet") is a successful
    read, while "no fence …" on remove is not_found.
    """
    low = text.strip().lower()
    if action in ("revoke", "fence_remove", "unremind", "rearm",
                  "share_stop") and low.startswith(
            ("no fence", "no reminder", "no share", "no active share",
             "no grant")):
        return "not_found"
    if "not evaluated" in low or low.startswith(
            ("live sharing is off", "couldn't start that share")):
        return "refused"
    if low.startswith(("usage:", "unknown scope", "bad coordinates",
                       "bad point", "fence shape must",
                       "fire_on must", "minutes must",
                       "decisions takes", "couldn't build that fence",
                       "unknown /location")):
        return "bad_input"
    if low.startswith("couldn't"):
        return "upstream"
    return None


def _page_text(text: str, limit: int, offset: int):
    lines = text.splitlines()
    bullets = [i for i, line in enumerate(lines)
               if line.strip().startswith("•")]
    if not bullets:
        return [], {"count": 0, "total": 0, "has_more": False}, text
    rows = [lines[i].strip().lstrip("•").strip() for i in bullets]
    page, meta = _qpage(rows, limit, offset)
    header = lines[:bullets[0]]
    footer = [line for line in lines[bullets[-1] + 1:] if line.strip()]
    paged = "\n".join(header + [f"  • {row}" for row in page] + footer)
    return page, meta, paged


def location_query(action="status", *, params=None, sub="", scope="",
                   shape="", point="", points="", lat=None, lon=None,
                   radius_m=None, label="", ref="", fence="",
                   fire_on="", message="", chat="", minutes=None,
                   precision="", person="owner", root=None,
                   limit=20, offset=0):
    """Composed location surface: paged scopes/precisions catalogue,
    consent/fences/reminders/shares/decisions reads, and grant/
    revoke/fence/remind/pin/share mutations delegating to the organ
    exactly. Consent is owner sovereignty and stays; the share
    ceiling is the organ's (``NM_LOCATION_MAX_SHARE_S``, 0 =
    unlimited — no cap is added here). Validation before any store
    touch; provenance named; lists paged with known total."""
    action = str(action or "status").strip().lower()
    if params is not None and not isinstance(params, dict):
        return _qbad("params must be an object")
    args = dict(params or {})

    def pick(name: str, explicit: Any, default: Any = "") -> Any:
        if explicit not in (None, ""):
            return explicit
        return args.get(name, default)

    sub = str(pick("sub", sub) or "").strip().lower()
    # Brain-tool vocabulary (consent/fence/remind/share + sub) maps
    # onto the canonical actions; canonical names need no sub.
    aliases = {
        ("consent", "grant"): "grant", ("consent", "revoke"): "revoke",
        ("consent", "list"): "consent", ("fence", "add"): "fence_add",
        ("fence", "list"): "fences",
        ("fence", "remove"): "fence_remove",
        ("remind", "add"): "remind", ("remind", "list"): "reminders",
        ("remind", "remove"): "unremind", ("remind", "rearm"): "rearm",
        ("share", "start"): "share_start",
        ("share", "stop"): "share_stop",
        ("share", "status"): "share",
        ("share", "decisions"): "share_decisions",
    }
    if (action, sub) in aliases:
        action = aliases[(action, sub)]
    elif action in ("fence",) or (sub and action in
                                  ("consent", "remind", "share")):
        return _qbad(f"unknown location sub {sub!r} for {action!r}")
    if action not in _QUERY_ACTIONS:
        return _qbad(f"unknown location action {action!r}")
    for name, val in (("limit", limit), ("offset", offset)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _qbad(f"{name} must be an integer")
    if limit < 1 or offset < 0:
        return _qbad("limit >= 1, offset >= 0")
    scope = str(pick("scope", scope) or "").strip().lower()
    if scope and scope not in _SCOPE_NOTES:
        return _qbad(f"unknown scope {scope!r}")
    if action in ("grant", "revoke") and not scope:
        return _qbad(f"location {action} needs scope")
    shape = str(pick("shape", shape) or "").strip().lower()
    if shape and shape not in ("circle", "polygon"):
        return _qbad(f"unknown fence shape {shape!r}")
    precision = str(pick("precision", precision)
                    or "exact").strip().lower()
    if precision not in _PRECISION_NOTES:
        return _qbad(f"unknown precision {precision!r}")
    fire_on = str(pick("fire_on", fire_on)
                  or "enter").strip().lower()
    if fire_on not in ("enter", "exit"):
        return _qbad("fire_on must be enter or exit")
    person = str(pick("person", person) or "owner").strip()
    if not person:
        return _qbad("person must not be empty")
    root = pick("root", root, None)
    label = str(pick("label", label) or "fence").strip() or "fence"
    message = str(pick("message", message) or "").strip()
    ref = _qtoken(pick("ref", ref) or args.get("id", ""))
    fence = _qtoken(pick("fence", fence))
    chat = _qtoken(pick("chat", chat))
    # Point: explicit point, else lat/lon pair.
    raw_point = pick("point", point)
    if raw_point in (None, "") and (lat is not None
                                    or lon is not None
                                    or "lat" in args or "lon" in args):
        raw_point = (pick("lat", lat), pick("lon", lon))
    coords = _qpoint(raw_point) if raw_point not in (None, "") else None
    radius = _qnumber(pick("radius_m", radius_m,
                           args.get("radius")))
    mins = _qnumber(pick("minutes", minutes))
    tail = ""
    if action == "status":
        tail = "status"
    elif action == "consent":
        tail = "consent"
    elif action in ("grant", "revoke"):
        tail = f"consent {action} {scope}"
    elif action == "fences":
        tail = "fence list"
    elif action == "fence_remove":
        if not ref:
            return _qbad("location fence_remove needs ref")
        tail = f"fence remove {ref}"
    elif action == "fence_add":
        if shape == "circle":
            if coords is None:
                return _qbad("location fence_add circle needs point "
                             "lat,lon in range")
            if radius is None or radius <= 0:
                return _qbad("location fence_add circle needs "
                             "radius_m > 0")
            tail = (f"fence add circle {coords[0]},{coords[1]} "
                    f"{radius:g} {label}")
        elif shape == "polygon":
            raw_points = pick("points", points)
            if isinstance(raw_points, str):
                parts = [p.strip() for p in raw_points.split(";")
                         if p.strip()]
            elif isinstance(raw_points, (list, tuple)):
                parts = list(raw_points)
            else:
                parts = []
            parsed = [_qpoint(p) for p in parts]
            if len(parsed) < 3 or any(p is None for p in parsed):
                return _qbad("location fence_add polygon needs >= 3 "
                             "points, each lat,lon in range")
            joined = ";".join(f"{p[0]},{p[1]}" for p in parsed)
            tail = f"fence add polygon {joined} {label}"
        else:
            return _qbad("location fence_add needs "
                         "shape=circle|polygon")
    elif action == "reminders":
        tail = "reminders"
    elif action == "remind":
        if not fence or not message:
            return _qbad("location remind needs fence and message")
        tail = f"remind {fence} {fire_on} {message}"
    elif action in ("unremind", "rearm"):
        if not ref:
            return _qbad(f"location {action} needs ref")
        tail = f"{action} {ref}"
    elif action == "pin":
        if coords is None:
            return _qbad("location pin needs point lat,lon in range")
        tail = f"pin {coords[0]},{coords[1]}"
    elif action == "share":
        tail = "share status"
    elif action == "share_decisions":
        # Broker limit 0 = all decisions; page locally, true total.
        tail = "share decisions 0"
    elif action == "share_stop":
        tail = f"share stop {ref}".strip()
    elif action == "share_start":
        if not chat:
            return _qbad("location share_start needs chat")
        if mins is None or mins <= 0:
            return _qbad("location share_start needs minutes > 0")
        tail = f"share start {chat} {mins:g} {precision}"
    try:
        if action == "home":
            from ..location.live import configured_max_share_s

            ceiling = configured_max_share_s()
            return {"ok": True, "action": action,
                    "actions": list(_QUERY_ACTIONS),
                    "reads": list(_QUERY_READS),
                    "scopes": list(_SCOPE_NOTES),
                    "precisions": list(_PRECISION_NOTES),
                    "shapes": ["circle", "polygon"],
                    "share_ceiling_s": ceiling,
                    "share_ceiling": ("unlimited" if ceiling == 0
                                      else f"{ceiling:g}s"),
                    "source": _QUERY_SOURCE,
                    "note": "consent is per scope and owner-granted; "
                            "pins are owner-supplied, never tracking"}
        if action in ("scopes", "precisions"):
            notes = _SCOPE_NOTES if action == "scopes" \
                else _PRECISION_NOTES
            rows = [{"name": n, "note": notes[n]} for n in notes]
            page, meta = _qpage(rows, limit, offset)
            return {"ok": True, "action": action, action: page,
                    **meta, "source": _QUERY_SOURCE}
        text = _run_control(tail, root=root, person=person)
        if not isinstance(text, str) or not text.strip():
            return _qerr("upstream",
                         f"location {action} returned no result")
        kind = _classify(action, text)
        if kind:
            return _qerr(kind, text.strip())
        result: dict[str, Any] = {"ok": True, "action": action,
                                  "text": text,
                                  "source": _QUERY_SOURCE}
        if action in _LIST_KEYS:
            page, meta, paged = _page_text(text, limit, offset)
            result[_LIST_KEYS[action]] = page
            result.update(meta)
            result["text"] = paged
        return result
    except ValueError as exc:
        return _qbad(str(exc)[:400])
    except Exception as exc:  # noqa: BLE001 — named, never faked
        return _qerr("upstream", f"location {action} failed: {exc}")


def format_location_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity."""
    if not out.get("ok"):
        return f"location: {out.get('error') or 'failed'}"
    action = out.get("action")
    if action == "home":
        return ("Location ready — consent-gated fences, reminders "
                "and live shares, never tracking. "
                "Say 'location status' or 'show my fences'")
    if action in ("scopes", "precisions"):
        lines = [f"location {action} ({out.get('total', 0)})"]
        lines += [f"- {r['name']}: {r['note']}"
                  for r in out.get(action) or []]
        return "\n".join(lines)
    if action in _LIST_KEYS:
        rows = out.get(_LIST_KEYS[action]) or []
        if not rows and out.get("total", 0) == 0:
            return str(out.get("text") or f"no {action} yet")
        lines = [f"location {action} ({out.get('total', 0)})"]
        lines += [f"- {row}" for row in rows]
        return "\n".join(lines)
    return str(out.get("text") or "location done")
