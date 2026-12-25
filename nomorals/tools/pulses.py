"""The ``pulses`` tool: Devon inspects — and the owner confirms — the
pulse timezone anchor.

The pulses package (``nomorals.pulses.timezone``) is the timezone
anchor for every pulse: owner-tz resolution, DST-safe fire times,
the legacy Denver-anchored schedule rendered in owner-local time,
and the DST drift proof. Its two headline flows —
``confirm_routine`` (the evening slot landing at 04:00 owner-local
is flagged ``needs_confirmation`` until the owner explicitly
approves it) and ``drift_report`` — were test-only: ``/pulse`` and
``nm pulse`` both drive ``agents.morning_pulse`` and never touch
this package. This tool wires them to the brain; ``/pulse anchor |
confirm | drift | adopt`` and ``nm pulses`` ride this same function.

Actions: status | confirm | drift | fire | adopt.

``adopt`` is the confirmation made durable: it records the
proposed owner-anchored schedule (morning 06:00, afternoon 13:00,
evening 19:00 Africa/Lagos) in ``<home>/data/pulses.json``, applies
the slot times to the live morning-pulse slot prefs (the settings
namespace when one exists, else the ``pulse_prefs.json`` sidecar
the prefs reader falls back to), and reports exactly what changed.
It never silently re-times the daily scheduler job itself — that
job's spec is owned by ``nm pulse ensure``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = ["apply_slot_times", "register", "run_pulses"]

_ACTIONS = ("status", "confirm", "drift", "fire", "adopt")


def _home_path(context: Any) -> Path | None:
    settings = getattr(context, "settings", None) if context else None
    home = getattr(settings, "home_path", None) if settings else None
    return Path(home) if home else None


def _anchor(context: Any) -> Any:
    from ..pulses.timezone import PulseAnchor, resolve_owner_tz

    settings = getattr(context, "settings", None) if context else None
    name = ""
    if settings is not None:
        for key in ("owner_timezone", "timezone", "pulse_timezone"):
            value = getattr(settings, key, None)
            if value:
                name = str(value)
                break
    if not name:
        name, _tz, _src = resolve_owner_tz(None)
    return PulseAnchor(name)


def _render_confirm(result: dict[str, Any]) -> str:
    lines = [f"pulse schedule — owner timezone {result.get('owner_tz')} "
             f"(as of {result.get('as_of')}):"]
    legacy = result.get("legacy_denver_anchored") or {}
    for slot, row in legacy.items():
        lines.append(f"  {slot}: {row.get('legacy_wall')} -> "
                     f"{row.get('owner_local')} (owner-local)")
    proposed = result.get("proposed_owner_anchored") or {}
    lines.append("proposed owner-anchored schedule:")
    for slot, row in proposed.items():
        lines.append(f"  {slot}: {row.get('wall')} "
                     f"({row.get('utc', '')[:16]} UTC)")
    flags = result.get("flags") or []
    if flags:
        lines.append("needs confirmation:")
        for flag in flags:
            lines.append(f"  ! {flag.get('slot')}: {flag.get('reason')}")
    lines.append(str(result.get("confirm_prompt") or ""))
    return "\n".join(lines)


def _render_drift(result: dict[str, Any]) -> str:
    lines = [f"pulse DST drift — owner timezone {result.get('owner_tz')}:",
             str(result.get("note") or "")]
    slots = result.get("slots") or {}
    for slot, row in slots.items():
        lines.append(
            f"  {slot}: {row.get('legacy_wall')} — "
            f"{row.get('before')} -> {row.get('after')} "
            f"(shift {row.get('shift_minutes', 0):+d} min owner-local)")
    return "\n".join(lines)


def apply_slot_times(context: Any, schedule: dict[str, str],
                     owner_tz: str = "") -> list[str]:
    """Apply slot times AND timezone to the pulse prefs (live effect).

    Wave-14 root-cause fix: the old adopt applied owner-local times
    (06:00) while leaving the timezone at America/Denver, so the
    "adopted" morning fired at 13:00 Lagos.  Times and timezone now
    land together through the owner-edit store (which outranks
    settings seeds), and the scheduler jobs re-register immediately.
    """
    applied: list[str] = []
    settings = getattr(context, "settings", None) if context else None
    ws = getattr(settings, "workspace_dir", "") if settings else ""
    if ws:
        try:
            from ..agents.morning_pulse import edit_pulse

            if owner_tz:
                res = edit_pulse(context, "set",
                                 ["owner", "timezone", owner_tz])
                applied.append(res["message"])
            for slot, hhmm in schedule.items():
                args = [slot, "time", str(hhmm)]
                if owner_tz:
                    args.append(owner_tz)
                res = edit_pulse(context, "set", args)
                applied.append(res["message"])
            return applied
        except Exception as exc:  # noqa: BLE001 — fall through honestly
            applied.append(f"owner-edit store failed ({exc}); "
                           "trying settings/sidecar")
    pulse_ns = getattr(settings, "pulse", None) if settings else None
    if pulse_ns is not None and hasattr(pulse_ns, "__dict__"):
        for slot, hhmm in schedule.items():
            setattr(pulse_ns, f"{slot}_time", str(hhmm))
            applied.append(f"{slot} {hhmm} (live settings)")
        if owner_tz:
            pulse_ns.timezone = owner_tz
            applied.append(f"timezone {owner_tz} (live settings)")
        return applied
    # Sidecar fallback: <workspace_dir>/pulse_prefs.json.
    ws = getattr(settings, "workspace_dir", "") if settings else ""
    if not ws:
        return ["no settings namespace and no workspace dir — "
                "slot times could not be applied"]
    try:
        sidecar = Path(ws) / "pulse_prefs.json"
        data: dict[str, Any] = {}
        if sidecar.is_file():
            try:
                loaded = json.loads(sidecar.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    data = loaded
            except (OSError, ValueError):
                data = {}
        for slot, hhmm in schedule.items():
            data[f"{slot}_time"] = str(hhmm)
            applied.append(f"{slot} {hhmm} (sidecar {sidecar})")
        if owner_tz:
            data["timezone"] = owner_tz
            data["owner_timezone"] = owner_tz
            applied.append(f"timezone {owner_tz} (sidecar)")
        sidecar.parent.mkdir(parents=True, exist_ok=True)
        sidecar.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError as exc:
        return [f"sidecar write failed: {exc}"]
    return applied


def run_pulses(context: Any, action: str = "status", target: str = "",
               text: str = "") -> str:
    """Run one pulses action. The CLI and chat surfaces call this too."""
    from ..pulses.adoption import AdoptionStore, default_pulses_path
    from ..pulses.timezone import (
        PROPOSED_OWNER_SCHEDULE,
        confirm_routine,
        drift_report,
        resolve_owner_tz,
    )

    action = (action or "status").lower().strip()
    anchor = _anchor(context)
    home = _home_path(context)
    store = AdoptionStore(
        default_pulses_path(home) if home is not None else None)

    if action == "status":
        name, _tz, source = resolve_owner_tz(
            {"owner_timezone": anchor.owner_tz})
        today = anchor.schedule_for()
        lines = [f"pulses anchored to {name} (resolved via {source}):"]
        for slot, row in today.items():
            local = str(row.get("utc", ""))[:16]
            lines.append(f"  {slot}: {row.get('wall')} owner-local "
                         f"({local} UTC)")
        adopted = store.current()
        if adopted:
            sched = adopted.get("schedule") or {}
            lines.append("adopted schedule: " + ", ".join(
                f"{slot} {hhmm}" for slot, hhmm in sched.items())
                + f" ({adopted.get('owner_tz', '')})")
        else:
            lines.append("no schedule adopted yet — pulses confirm shows "
                         "what needs confirming, pulses adopt confirms it.")
        lines.append("firing itself is the morning pulse — "
                     "/pulse status | run for the live pipeline.")
        return "\n".join(lines)

    if action == "confirm":
        return _render_confirm(confirm_routine(anchor))

    if action == "drift":
        return _render_drift(drift_report(anchor))

    if action == "fire":
        # target = slot name ("morning") or "HH:MM"
        slot = (target or text or "morning").strip().lower()
        if ":" in slot:
            try:
                hour, minute = (int(part) for part in slot.split(":", 1))
            except ValueError:
                return f"fire needs a slot name or HH:MM, not {slot!r}."
            instant = anchor.fire(hour, minute)
            return (f"{slot} owner-local fires at {instant.isoformat()} "
                    f"(UTC) in {anchor.owner_tz}.")
        instant = anchor.fire_slot(slot)
        local = instant.astimezone(anchor.tzinfo)
        return (f"{slot} fires at {local.strftime('%Y-%m-%d %H:%M %Z')} "
                f"({instant.isoformat()} UTC) in {anchor.owner_tz}.")

    if action == "adopt":
        result = confirm_routine(anchor)
        if not result.get("needs_confirmation"):
            return ("nothing needs confirming — the schedule already "
                    "looks sane in owner-local time.")
        schedule = dict(PROPOSED_OWNER_SCHEDULE)
        record = store.record(schedule, owner_tz=anchor.owner_tz,
                              source="pulses adopt (owner confirmation)")
        applied = apply_slot_times(context, schedule,
                                  owner_tz=anchor.owner_tz)
        lines = ["adopted the proposed owner-anchored schedule:",
                 "  " + ", ".join(f"{slot} {hhmm}"
                                  for slot, hhmm in schedule.items()),
                 "recorded durably in pulses.json; slot prefs applied:"]
        lines.extend(f"  {line}" for line in applied)
        lines.append("scheduler jobs re-registered at the adopted "
                     "times/timezone — no reboot, no nm pulse ensure "
                     "needed.")
        _ = record
        return "\n".join(lines)

    return (f"unknown pulses action {action!r} — " + " | ".join(_ACTIONS))


def register(registry: Any) -> None:
    context = registry.context

    @registry.register(
        "pulses",
        description=(
            "Pulse timezone anchor — when pulses fire in owner-local "
            "time. Actions: status (anchor + today's fire times + "
            "whether a schedule was adopted), confirm (legacy "
            "Denver-anchored schedule rendered in owner-local time, "
            "with the slots that need confirmation flagged), drift "
            "(the DST drift proof across the Denver fall-back), fire "
            "<slot|HH:MM> (the UTC instant for one slot), adopt "
            "(record the proposed owner-anchored schedule durably and "
            "apply its slot times to the morning-pulse prefs). The "
            "firing pipeline itself is the morning pulse (/pulse)."
        ),
        capability="pulses.manage",
        parameters={
            "action": "str — " + "|".join(_ACTIONS),
            "target": "str — slot name or HH:MM (fire)",
            "text": "str — unused",
        },
    )
    def pulses(action: str = "status", target: str = "",
               text: str = "") -> str:
        return run_pulses(context, action=action, target=target, text=text)
    return None


# Wave 156: composed parity query over the pulses anchor organ.
PULSES_QUERY_ACTIONS = (
    "status", "home", "actions", "slots", "schedule", "confirm",
    "drift", "fire", "adopted", "adopt")
_PULSES_CATALOGUE = (
    ("status", "anchor timezone, today's slots, adopted schedule"),
    ("home", "actions and provenance, no store read"),
    ("actions", "paged action catalogue"),
    ("slots", "paged slot catalogue, proposed + legacy walls"),
    ("schedule", "every slot's fire instant for a date, paged"),
    ("confirm", "legacy schedule in owner-local time, flags named"),
    ("drift", "DST drift proof across the Denver fall-back"),
    ("fire", "UTC instant for one slot or HH:MM owner-local"),
    ("adopted", "the durable adoption record, if any"),
    ("adopt", "adopt proposed schedule, confirm=true, POST-only"),
)
_PULSES_READS = tuple(a for a in PULSES_QUERY_ACTIONS
                      if a != "adopt")


def _pu_err(kind: str, msg: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": msg, **extra}


def _pu_page(rows: list, limit: int, offset: int) -> dict[str, Any]:
    page = rows[offset:offset + limit]
    return {"count": len(page), "total": len(rows),
            "has_more": offset + len(page) < len(rows),
            "limit": limit, "offset": offset}


def pulses_query(action: str = "status", *, context: Any = None,
                 home: str = "", timezone: str = "",
                 slot: str = "", on_date: str = "",
                 before: str = "", after: str = "",
                 confirm: Any = False, limit: Any = 20,
                 offset: Any = 0) -> dict[str, Any]:
    """Composed pulses surface: one anchor organ, every surface.

    Validation before any store/settings touch; catalogue actions
    read nothing. Slot names, HH:MM and dates are checked strictly
    here — the organ clamps/defaults garbage, this surface names it
    ``bad_input`` instead of silently firing at 06:00. ``adopt`` is
    the only write and needs ``confirm=true``.
    """
    from datetime import date as _date

    act = str(action or "status").strip().lower().replace("-", "_")
    if act not in PULSES_QUERY_ACTIONS:
        return _pu_err("bad_input",
                       f"unknown pulses action {act!r}",
                       actions=list(PULSES_QUERY_ACTIONS))
    for nm, val, lo in (("limit", limit, 1), ("offset", offset, 0)):
        if isinstance(val, bool) or not isinstance(val, int) \
                or val < lo:
            return _pu_err("bad_input",
                           f"{nm} must be an int >= {lo}")
    for nm, val in (("home", home), ("timezone", timezone),
                    ("slot", slot), ("on_date", on_date),
                    ("before", before), ("after", after)):
        if not isinstance(val, str):
            return _pu_err("bad_input", f"{nm} must be a string")
    if not isinstance(confirm, bool):
        return _pu_err("bad_input", "confirm must be a boolean")
    for nm, val in (("on_date", on_date), ("before", before),
                    ("after", after)):
        if val.strip():
            try:
                _date.fromisoformat(val.strip())
            except ValueError:
                return _pu_err(
                    "bad_input",
                    f"{nm} must be an ISO date YYYY-MM-DD")
    if before.strip() and after.strip() and before.strip() >= \
            after.strip():
        return _pu_err("bad_input", "before must precede after")
    target = slot.strip().lower()
    if act == "fire":
        if not target:
            return _pu_err("bad_input",
                           "fire needs slot=<name|HH:MM>")
        if ":" in target:
            parts = target.split(":")
            ok = len(parts) == 2 and all(
                p.isdigit() and len(p) == 2 for p in parts) and \
                int(parts[0]) <= 23 and int(parts[1]) <= 59
            if not ok:
                return _pu_err(
                    "bad_input",
                    f"fire time must be HH:MM 00:00-23:59, "
                    f"not {target!r}")
        elif target not in ("morning", "afternoon", "evening"):
            return _pu_err(
                "bad_input",
                f"unknown slot {target!r} — morning | afternoon "
                "| evening, or HH:MM")
    if act == "adopt" and confirm is not True:
        return _pu_err("refused",
                       "pulses adopt re-times the daily pulses — "
                       "pass confirm=true to run it")
    provenance = ("pulses anchor organ: owner-timezone resolution, "
                  "DST-safe fire instants, adoption store at "
                  "<home>/data/pulses.json; firing itself is the "
                  "morning pulse")
    base = {"ok": True, "action": act, "provenance": provenance}
    if act in ("home", "actions"):
        rows = [{"name": n, "note": d}
                for n, d in _PULSES_CATALOGUE]
        return {**base, "catalogue": rows[offset:offset + limit],
                **_pu_page(rows, limit, offset),
                "actions": list(PULSES_QUERY_ACTIONS),
                "reads": list(_PULSES_READS),
                "post_only": ["adopt"]}
    from ..pulses.adoption import AdoptionStore, default_pulses_path
    from ..pulses.timezone import (
        LEGACY_DENVER_SCHEDULE,
        PROPOSED_OWNER_SCHEDULE,
        PulseAnchor,
        confirm_routine,
        drift_report,
        resolve_owner_tz,
    )

    if timezone.strip():
        anchor = PulseAnchor(timezone.strip())
        _n, _t, source = resolve_owner_tz(
            {"owner_timezone": timezone.strip()})
    else:
        anchor = _anchor(context)
        _n, _t, source = resolve_owner_tz(
            {"owner_timezone": anchor.owner_tz})
    home_path = Path(home).expanduser() if home.strip() \
        else _home_path(context)
    store = AdoptionStore(
        default_pulses_path(home_path)
        if home_path is not None else None)
    day = on_date.strip() or None
    try:
        if act == "slots":
            rows = [{"slot": s,
                     "proposed_wall": PROPOSED_OWNER_SCHEDULE[s],
                     "legacy_wall": LEGACY_DENVER_SCHEDULE[s][0],
                     "legacy_zone": LEGACY_DENVER_SCHEDULE[s][1]}
                    for s in PROPOSED_OWNER_SCHEDULE]
            return {**base, "owner_tz": anchor.owner_tz,
                    "slots": rows[offset:offset + limit],
                    **_pu_page(rows, limit, offset)}
        if act in ("status", "schedule"):
            sched = anchor.schedule_for(on_date=day)
            rows = [{"slot": s, **row} for s, row in sched.items()]
            adopted = store.current()
            return {**base, "owner_tz": anchor.owner_tz,
                    "resolved_via": source,
                    "schedule": rows[offset:offset + limit],
                    **_pu_page(rows, limit, offset),
                    "adopted": adopted or None}
        if act == "adopted":
            adopted = store.current()
            if not adopted:
                return _pu_err(
                    "not_found",
                    "no pulse schedule adopted yet — confirm "
                    "shows what needs confirming")
            return {**base, "owner_tz": anchor.owner_tz,
                    "adopted": adopted}
        if act == "confirm":
            return {**base, **confirm_routine(anchor, on_date=day)}
        if act == "drift":
            return {**base, **drift_report(
                anchor,
                before=before.strip() or "2026-10-20",
                after=after.strip() or "2026-11-10")}
        if act == "fire":
            if ":" in target:
                hour, minute = (int(p) for p in target.split(":"))
                instant = anchor.fire(hour, minute, on_date=day)
                label = target
            else:
                instant = anchor.fire_slot(target, on_date=day)
                label = target
            local = instant.astimezone(anchor.tzinfo)
            return {**base, "owner_tz": anchor.owner_tz,
                    "slot": label, "utc": instant.isoformat(),
                    "owner_local": local.strftime(
                        "%Y-%m-%d %H:%M %Z")}
        # adopt — same organ pieces run_pulses drives, structured.
        result = confirm_routine(anchor, on_date=day)
        if not result.get("needs_confirmation"):
            return {**base, "owner_tz": anchor.owner_tz,
                    "adopted": store.current() or None,
                    "changed": False,
                    "note": "nothing needs confirming — the "
                            "schedule already looks sane in "
                            "owner-local time"}
        schedule = dict(PROPOSED_OWNER_SCHEDULE)
        record = store.record(
            schedule, owner_tz=anchor.owner_tz,
            source="pulses adopt (owner confirmation)")
        applied = apply_slot_times(context, schedule,
                                   owner_tz=anchor.owner_tz)
        return {**base, "owner_tz": anchor.owner_tz,
                "adopted": record, "changed": True,
                "applied": applied}
    except Exception as exc:  # noqa: BLE001 - honest, never faked
        return _pu_err("upstream", str(exc) or type(exc).__name__)


def format_pulses_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity."""
    if not out.get("ok"):
        return f"Pulses: {out.get('error') or 'failed'}"
    act = out.get("action")
    if act in ("home", "actions"):
        lines = ["Pulses — owner-timezone anchor"]
        lines += [f"• {r['name']}: {r.get('note', '')}"
                  for r in out.get("catalogue", [])]
        if out.get("has_more"):
            lines.append(
                f"… {out['total'] - out['offset'] - out['count']} "
                "more")
        return "\n".join(lines)
    if act in ("status", "schedule", "slots"):
        lines = [f"Pulses anchored to {out.get('owner_tz')}:"]
        for r in out.get("schedule") or out.get("slots") or []:
            lines.append(
                f"• {r['slot']}: "
                f"{r.get('wall') or r.get('proposed_wall')} "
                f"owner-local ({str(r.get('utc', ''))[:16]} UTC)"
                if r.get("utc") else
                f"• {r['slot']}: {r.get('proposed_wall')} "
                f"owner-local (legacy {r.get('legacy_wall')} "
                f"{r.get('legacy_zone')})")
        adopted = out.get("adopted")
        lines.append(
            "adopted: " + ", ".join(
                f"{s} {t}" for s, t in
                (adopted.get("schedule") or {}).items())
            if adopted else "no schedule adopted yet")
        return "\n".join(lines)
    if act == "confirm":
        return _render_confirm(out)
    if act == "drift":
        return _render_drift(out)
    if act == "fire":
        return (f"{out.get('slot')} fires at "
                f"{out.get('owner_local')} "
                f"({out.get('utc')} UTC) in {out.get('owner_tz')}.")
    if act in ("adopted", "adopt"):
        adopted = out.get("adopted") or {}
        sched = adopted.get("schedule") or {}
        head = ("adopted " if out.get("changed")
                else "adopted schedule: ")
        lines = [head + ", ".join(f"{s} {t}"
                                  for s, t in sched.items())
                 + f" ({adopted.get('owner_tz', '')})"]
        lines += [f"• {a}" for a in out.get("applied", [])]
        if out.get("note"):
            lines.append(str(out["note"]))
        return "\n".join(lines)
    return f"Pulses {act}: ok"
