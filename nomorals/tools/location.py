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

__all__ = ["register"]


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
