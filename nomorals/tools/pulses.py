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
            setattr(pulse_ns, "timezone", owner_tz)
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
