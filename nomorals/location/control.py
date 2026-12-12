"""``/location`` — the one control over the location organ, shared by
chat, the console (``nm location``) and the brain (``location`` tool).

The organ itself is primitives, never tracking: every evaluation
takes a location the owner *supplied* (a pin in chat), consent is
opt-in per scope and re-checked at evaluation time, and nothing
here polls GPS.  This control is the dedicated surface the census
found missing — fences and reminders were reachable only through
``/map fence …`` (which keeps working over the same store; this
control composes with it, it does not redo it), consent had no
surface at all, and the live-share cap was a hard constant.

Verbs (never raises — every failure is a sentence naming the fix):

* ``/location`` — status: consent, fences, reminders, live shares
* ``/location consent`` — grants per scope
  ``/location consent grant <geofence|reminders|live-share>``
  ``/location consent revoke <scope>``
* ``/location fence add circle <lat,lon> <radius_m> <label>``
  ``/location fence add polygon <lat,lon>;<lat,lon>;… <label>``
  ``/location fence list`` · ``/location fence remove <id|label>``
  (adding a fence IS the opt-in grant for scope ``geofence``,
  mirroring ``/map fence``; edit stays on ``/map fence edit``)
* ``/location remind <fence> <enter|exit> <message>``
  ``/location reminders`` · ``/location unremind <id>``
  · ``/location rearm <id>``
* ``/location pin <lat,lon>`` — evaluate one supplied update
  against the fences (needs the ``geofence`` grant)
* ``/location share start <chat> <minutes> [precision]``
  ``/location share stop [id]`` · ``/location share status``
  · ``/location share decisions [N]``
  (live shares ride the same ``NM_MAPS_LIVE_SHARE`` gate as
  ``/map share``; the share ceiling is ``NM_LOCATION_MAX_SHARE_S``,
  ``0`` = unlimited)
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .fences import SCOPE_GEOFENCE, SCOPE_REMINDERS
from .live import SCOPE_LIVE_SHARE

__all__ = ["control_location", "USAGE", "location_root"]

USAGE = (
    "📍 location — consent-gated places, never tracking:\n"
    "`/location` — status\n"
    "`/location consent` — grants per scope\n"
    "`/location consent grant <geofence|reminders|live-share>`\n"
    "`/location consent revoke <scope>`\n"
    "`/location fence add circle <lat,lon> <radius_m> <label>`\n"
    "`/location fence add polygon <lat,lon>;<lat,lon>;… <label>`\n"
    "`/location fence list` · `/location fence remove <id|label>`\n"
    "`/location remind <fence> <enter|exit> <message>`\n"
    "`/location reminders` · `/location unremind <id>`\n"
    "`/location rearm <id>`\n"
    "`/location pin <lat,lon>` — evaluate one supplied update\n"
    "`/location share start <chat> <minutes> [precision]`\n"
    "`/location share stop [id]` · `/location share status`\n"
    "`/location share decisions [N]`"
)

_SCOPES = (SCOPE_GEOFENCE, SCOPE_REMINDERS, SCOPE_LIVE_SHARE)


def location_root(context: Any = None) -> Path:
    """The location state root — the same root the broker,
    ConsentStore and ``/map fence`` use, so all three agree."""
    from .privacy import default_location_root

    settings = getattr(context, "settings", None) if context else None
    home = None
    if settings is not None:
        home = getattr(settings, "home_path", None) \
            or getattr(settings, "home", None)
    return (Path(home) / "location") if home else default_location_root()


@dataclass
class _Stores:
    store: Any
    consent: Any
    broker: Any


def _stores_for(context: Any = None,
                root: Path | str | None = None) -> _Stores:
    from .fences import FenceStore
    from .live import LiveLocationBroker
    from .privacy import ConsentStore

    base = Path(root) if root is not None else location_root(context)
    return _Stores(store=FenceStore(base), consent=ConsentStore(base),
                   broker=LiveLocationBroker(base))


def _parse_latlon(text: str) -> tuple[float, float] | None:
    try:
        lat_s, lon_s = text.split(",", 1)
        lat, lon = float(lat_s), float(lon_s)
    except (ValueError, AttributeError):
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None
    return lat, lon


def _status(stores: _Stores, person: str) -> str:
    fences = stores.store.fences()
    reminders = stores.store.reminders()
    shares = stores.broker.sessions(person)
    active = [s for s in shares if s.state == "active"]
    lines = ["📍 location — consent-gated, never tracking:"]
    for scope in _SCOPES:
        mark = ("✅ granted"
                if stores.consent.has_consent(person, scope)
                else "❌ not granted")
        lines.append(f"  • consent {scope}: {mark}")
    lines.append(f"  • fences: {len(fences)}"
                 + (f" ({stores.store.degraded_reason()})"
                    if stores.store.degraded_reason() else ""))
    lines.append(f"  • reminders: {len(reminders)} "
                 f"({sum(1 for r in reminders if r.fired)} fired)")
    lines.append(f"  • live shares: {len(active)} active "
                 f"of {len(shares)} total")
    lines.append("")
    lines.append("Grant consent first: "
                 "`/location consent grant geofence`")
    return "\n".join(lines)


def _consent_cmd(stores: _Stores, person: str,
                 words: list[str]) -> str:
    if not words:
        lines = ["📍 consent (owner, per scope — a grant for one "
                 "never implies another):"]
        for scope in _SCOPES:
            mark = ("✅ granted"
                    if stores.consent.has_consent(person, scope)
                    else "❌ not granted")
            lines.append(f"  • {scope}: {mark}")
        return "\n".join(lines)
    verb = words[0].lower()
    if verb == "grant" and len(words) >= 2:
        scope = words[1].lower()
        if scope not in _SCOPES:
            return (f"unknown scope {scope!r} — one of "
                    + ", ".join(_SCOPES))
        stores.consent.grant(person, scope)
        return f"✅ consent granted for scope `{scope}`."
    if verb == "revoke" and len(words) >= 2:
        scope = words[1].lower()
        rec = stores.consent.revoke(person, scope)
        if rec is None:
            return f"no grant to revoke for scope `{scope}`."
        return (f"✅ consent revoked for scope `{scope}` — later "
                "evaluations for it refuse until granted again.")
    return ("usage: `/location consent` | `/location consent grant "
            "<scope>` | `/location consent revoke <scope>`")


def _fence_cmd(stores: _Stores, person: str,
               words: list[str]) -> str:
    from .fences import new_fence_id
    from .geofence import circle_fence, polygon_fence
    from .primitives import LatLon

    store = stores.store
    if not words:
        return ("usage: `/location fence add circle <lat,lon> "
                "<radius_m> <label>` | `/location fence add polygon "
                "<lat,lon>;<lat,lon>;… <label>` | `/location fence "
                "list` | `/location fence remove <id|label>`")
    verb = words[0].lower()
    if verb == "list":
        fences = store.fences()
        if not fences:
            return ("no fences yet — `/location fence add circle "
                    "<lat,lon> <radius_m> <label>` saves one.")
        _, states, _ = store.load_all()
        lines = [f"📍 {len(fences)} fence(s):"]
        for fence in fences:
            state = states.get(fence.id)
            where = ("inside" if state and state.inside else
                     "outside" if state and state.inside is False
                     else "unknown")
            if fence.kind == "circle":
                shape = (f"circle, {fence.radius_m:g} m around "
                         f"{fence.center.lat:.5f},{fence.center.lon:.5f}"
                         if fence.center is not None else "circle")
            else:
                shape = f"polygon, {len(fence.vertices)} points"
            lines.append(f"  • {fence.name} `{fence.id}` — {shape} "
                         f"({where})")
        return "\n".join(lines)
    if verb == "remove" and len(words) >= 2:
        fence = store.resolve_fence(words[1])
        if fence is None:
            return f"no fence {words[1]!r} — `/location fence list`."
        store.remove_fence(fence.id)
        return f"🗑️ fence `{fence.name}` removed (with its reminders)."
    if verb == "add" and len(words) >= 4:
        shape = words[1].lower()
        try:
            if shape == "circle":
                ll = _parse_latlon(words[2])
                if ll is None:
                    return (f"bad coordinates {words[2]!r} — "
                            "use <lat,lon>, e.g. 6.5244,3.3792.")
                radius = float(words[3])
                label = " ".join(words[4:]) or "fence"
                fence = circle_fence(
                    new_fence_id(), label, LatLon(lat=ll[0], lon=ll[1]),
                    radius)
            elif shape == "polygon":
                points = []
                for part in words[2].split(";"):
                    ll = _parse_latlon(part.strip())
                    if ll is None:
                        return (f"bad point {part!r} — points are "
                                "<lat,lon> separated by `;`.")
                    points.append(LatLon(lat=ll[0], lon=ll[1]))
                label = " ".join(words[3:]) or "fence"
                fence = polygon_fence(new_fence_id(), label, points)
            else:
                return ("fence shape must be circle or polygon — "
                        "`/location fence add circle <lat,lon> "
                        "<radius_m> <label>`.")
        except (ValueError, TypeError) as exc:
            return f"couldn't build that fence: {exc}"
        store.add_fence(fence)
        # Adding a fence IS the opt-in grant (mirrors /map fence).
        stores.consent.grant(person, SCOPE_GEOFENCE)
        return (f"📍 fence `{fence.name}` saved (`{fence.id}`) — "
                "consent for scope `geofence` granted with it.")
    return ("usage: `/location fence add circle <lat,lon> <radius_m> "
            "<label>` | `/location fence add polygon "
            "<lat,lon>;<lat,lon>;… <label>` | `/location fence list` | "
            "`/location fence remove <id|label>` — edit a fence with "
            "`/map fence edit <fence> <field> <value>`.")


def _remind_cmd(stores: _Stores, person: str,
                words: list[str]) -> str:
    from .fences import new_reminder_id
    from .reminders import LocationReminder

    store = stores.store
    if not words:
        return ("usage: `/location remind <fence> <enter|exit> "
                "<message>`")
    verb = words[0].lower()
    if verb in ("reminders", "list"):
        reminders = store.reminders()
        if not reminders:
            return ("no reminders — `/location remind <fence> "
                    "<enter|exit> <message>` saves one.")
        lines = [f"🔔 {len(reminders)} reminder(s):"]
        for rem in reminders:
            state = ("fired" if rem.fired else
                     "off" if not rem.active else "armed")
            lines.append(f"  • `{rem.id}` — {rem.fire_on} "
                         f"{rem.fence_id}: {rem.message} ({state})")
        return "\n".join(lines)
    # /location remind <fence> <enter|exit> <message>
    if len(words) < 3:
        return ("usage: `/location remind <fence> <enter|exit> "
                "<message>`")
    fence = store.resolve_fence(words[0])
    if fence is None:
        return f"no fence {words[0]!r} — `/location fence list`."
    fire_on = words[1].lower()
    if fire_on not in ("enter", "exit"):
        return "fire_on must be `enter` or `exit`."
    message = " ".join(words[2:])
    rem = LocationReminder(id=new_reminder_id(), person_id=person,
                           fence_id=fence.id, message=message,
                           fire_on=fire_on)
    store.add_reminder(rem)
    stores.consent.grant(person, SCOPE_REMINDERS)
    return (f"🔔 reminder saved (`{rem.id}`) — fires when you "
            f"{fire_on} `{fence.name}`. Consent for scope "
            "`reminders` granted with it.")


def _unremind_cmd(stores: _Stores, words: list[str]) -> str:
    if not words:
        return "usage: `/location unremind <id>`"
    rem = stores.store.resolve_reminder(words[0])
    if rem is None:
        return f"no reminder {words[0]!r} — `/location reminders`."
    stores.store.remove_reminder(rem.id)
    return f"🗑️ reminder `{rem.id}` removed."


def _rearm_cmd(stores: _Stores, words: list[str]) -> str:
    if not words:
        return "usage: `/location rearm <id>`"
    if stores.store.rearm_reminder(words[0]):
        return f"🔔 reminder `{words[0]}` re-armed — it can fire again."
    return f"no reminder {words[0]!r} — `/location reminders`."


def _pin_cmd(stores: _Stores, person: str, words: list[str]) -> str:
    from .fences import evaluate_fence_update
    from .primitives import LatLon

    if not words:
        return "usage: `/location pin <lat,lon>`"
    ll = _parse_latlon(words[0])
    if ll is None:
        return (f"bad coordinates {words[0]!r} — use <lat,lon>, "
                "e.g. 6.5244,3.3792.")
    try:
        out = evaluate_fence_update(
            stores.store, stores.consent, person_id=person,
            loc=LatLon(lat=ll[0], lon=ll[1]))
    except Exception as exc:  # noqa: BLE001 - control never raises
        return (f"couldn't evaluate that pin: {exc} — grant consent "
                "first: `/location consent grant geofence`.")
    if not out.get("evaluated"):
        return (f"📍 pin {ll[0]:.5f},{ll[1]:.5f} not evaluated: "
                f"{out.get('reason')} — grant consent first: "
                "`/location consent grant geofence`.")
    events, fired = out.get("events", []), out.get("fired", [])
    lines = [f"📍 pin {ll[0]:.5f},{ll[1]:.5f} evaluated:"]
    if not events and not fired:
        lines.append("  • no fence crossed (baseline or still "
                     "inside/outside as before).")
    for ev in events:
        lines.append(f"  • {ev.get('event')} `{ev.get('fence_name')}`")
    for rem in fired:
        lines.append(f"  • 🔔 reminder fired: {rem.message}")
    return "\n".join(lines)


def _share_cmd(stores: _Stores, person: str,
               words: list[str]) -> str:
    from .live import LiveLocationError, configured_max_share_s

    broker = stores.broker
    if not words:
        return ("usage: `/location share start <chat> <minutes> "
                "[precision]` | `/location share stop [id]` | "
                "`/location share status` | `/location share decisions "
                "[N]`")
    verb = words[0].lower()
    if verb == "status":
        sessions = broker.sessions(person)
        if not sessions:
            return ("no live shares — `/location share start <chat> "
                    "<minutes> [precision]` opens one.")
        lines = ["📍 live shares:"]
        for s in sessions:
            lines.append(
                f"  • `{s.id}` → {', '.join(s.recipients)} — "
                f"{s.precision}, {s.state}")
        cap = configured_max_share_s()
        lines.append("share ceiling: "
                     + ("unlimited (NM_LOCATION_MAX_SHARE_S=0)"
                        if cap == 0 else f"{cap:.0f}s"))
        return "\n".join(lines)
    if verb == "decisions":
        limit = 20
        if len(words) > 1:
            try:
                limit = int(words[1])
            except ValueError:
                return ("decisions takes a number, e.g. "
                        "`/location share decisions 10`.")
        rows = broker.recent_decisions(limit=limit, subject=person)
        if not rows:
            return "no share decisions on record yet."
        lines = [f"📍 last {len(rows)} share decision(s):"]
        for row in rows:
            lines.append(
                f"  • {row.get('decision')} ({row.get('reason')}) — "
                f"session `{row.get('session_id')}`")
        return "\n".join(lines)
    if verb == "stop":
        sessions = broker.sessions(person)
        target = None
        if len(words) > 1:
            target = next((s for s in sessions
                           if s.id == words[1]
                           or s.id.startswith(words[1])), None)
            if target is None:
                return f"no share {words[1]!r} — `/location share status`."
        else:
            actives = [s for s in sessions if s.state == "active"]
            if not actives:
                return "no active share to stop."
            target = actives[0]
        broker.stop_session(target.id)
        return f"🛑 live share `{target.id}` stopped."
    if verb == "start":
        if len(words) < 3:
            return ("usage: `/location share start <chat> <minutes> "
                    "[precision]` — precision: exact | neighborhood | "
                    "city.")
        from ...maps.settings import map_settings

        if not map_settings().live_share_enabled:
            return ("live sharing is off — set NM_MAPS_LIVE_SHARE=1 "
                    "to light it (the same gate as `/map share`).")
        try:
            minutes = float(words[2])
        except ValueError:
            return f"minutes must be a number, got {words[2]!r}."
        precision = words[3].lower() if len(words) > 3 else "exact"
        try:
            session = broker.start_session(
                person, [words[1]], ttl_s=minutes * 60,
                precision=precision)
        except LiveLocationError as exc:
            return f"couldn't start that share: {exc}"
        except Exception as exc:  # noqa: BLE001 - control never raises
            return (f"couldn't start that share: {exc} — grant "
                    "consent first: "
                    "`/location consent grant live-share`.")
        return (f"📍 live share `{session.id}` open → {words[1]} "
                f"for {minutes:g} min at {precision} precision. "
                "`/location share stop` ends it early.")
    return ("usage: `/location share start <chat> <minutes> "
            "[precision]` | `/location share stop [id]` | "
            "`/location share status` | `/location share decisions [N]`")


def control_location(tail: str, *, context: Any = None,
                     chat_key: str = "", root: Path | str | None = None,
                     person_id: str = "owner") -> str:
    """The ``/location`` control.  Never raises.

    ``root`` overrides the state root (tests); ``person_id``
    overrides the subject (default the owner).  ``chat_key`` is
    accepted for the shared control shape and unused — location
    state is the owner's, not per-chat.
    """
    _ = chat_key
    stores = _stores_for(context, root)
    words = (tail or "").split()
    if not words:
        return _status(stores, person_id)
    verb = words[0].lower()
    rest = words[1:]
    if verb in ("help", "?"):
        return USAGE
    if verb == "status":
        return _status(stores, person_id)
    if verb == "consent":
        return _consent_cmd(stores, person_id, rest)
    if verb == "fence":
        return _fence_cmd(stores, person_id, rest)
    if verb == "remind":
        return _remind_cmd(stores, person_id, rest)
    if verb == "reminders":
        return _remind_cmd(stores, person_id, ["reminders"])
    if verb == "unremind":
        return _unremind_cmd(stores, rest)
    if verb == "rearm":
        return _rearm_cmd(stores, rest)
    if verb == "pin":
        return _pin_cmd(stores, person_id, rest)
    if verb == "share":
        return _share_cmd(stores, person_id, rest)
    return f"unknown /location verb {verb!r}.\n\n{USAGE}"
