"""Owner-controlled pulse slots: the editable schedule specialist.

Why this exists (Stephanie's live /pulse screenshot, 2026-12-22):
the morning slot showed ``23:00 America/Denver``, last runs were
weeks stale while the slot said "on", and Pulse Status / Pulse
Config returned the same text.  Root causes in the old shape:

* the defaults were a hardcoded Denver anchor
  (``morning_pulse.DEFAULT_PULSE_TIME``/``PULSE_TIMEZONE``) chosen so
  23:00 Denver lands at 06:00 Lagos — correct arithmetic, presented
  as "morning at 11pm" with no owner-local rendering;
* there was NO writer: no command could set a time, timezone,
  voice or on/off (the only prefs path was hand-editing settings,
  and a settings namespace silently shadowed the sidecar file);
* status rendered prefs + last-run marker only — it never checked
  the scheduler job, never computed next run, and never flagged a
  stale/missed slot, so "on" meant "the pref says on";
* status and config shared one renderer, so the two buttons were
  the same output with a different header word;
* missed-fire policy was hardwired ``skip`` with no owner control,
  so a slot missed while offline stayed missed forever, silently.

This specialist owns the fix as pure, testable machinery:

- **Validation with plain errors** — times (``7``, ``7:30``,
  ``7am``, ``7:30pm``, relative ``+15m``/``-1h`` for button
  steppers), IANA timezones (with friendly aliases), slot names,
  voice/enabled booleans, catch-up policies.  Bad input raises
  :class:`PulseConfigError` naming exactly what to type instead.
- **Durable store** — owner edits land in ``pulse_prefs.json``
  under ``slots``/``removed_slots``/``owner_timezone``/
  ``catchup_policy`` (atomic write, legacy flat keys preserved).
  Owner edits outrank settings seeds: what the owner last set by
  command or button is the truth.
- **TZ math** — next run / last due via the DST-safe
  :func:`nomorals.pulses.timezone.fire_at_local`, rendered in the
  owner's timezone AND UTC.
- **Stale/missed detection** — a slot whose last due passed
  without a delivery is flagged stale with a missed count, never
  dressed as healthy.
- **Catch-up policy, owner-settable** — ``skip`` (the historical
  owner order), ``catchup`` (run late on boot), or ``window:<h>``
  (run late only within h hours).  Global, with per-slot override.
- **Distinct renders** — :func:`render_status` (health: last/next,
  stale flags, job state, model state) vs :func:`render_config`
  (editable settings + the exact commands/buttons that change
  them).  They share no renderer; the command-truth audit pins
  that they can never collapse into each other again.

Owner sovereignty: unlimited slots, any time, any timezone, any
policy — validation only rejects input that cannot be honoured as
typed, and says why.  Nothing here fires a pulse; the pipeline in
``agents.morning_pulse`` owns firing and delivery.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .timezone import OWNER_TZ_DEFAULT, fire_at_local

__all__ = [
    "PulseConfigError",
    "CATCHUP_POLICIES",
    "parse_time",
    "validate_timezone",
    "slugify_slot",
    "parse_bool",
    "parse_policy",
    "load_store",
    "save_store",
    "next_run_utc",
    "last_due_utc",
    "staleness",
    "catchup_decision",
    "apply_edit",
    "normalize_scope",
    "scope_kind",
    "scoped_store",
    "apply_scoped_edit",
    "render_status",
    "render_config",
    "config_buttons",
    "status_buttons",
]

#: Catch-up policy vocabulary (``window:<hours>`` is the third form).
CATCHUP_POLICIES = ("skip", "catchup", "window")

_TZ_ALIASES = {
    "utc": "UTC", "gmt": "UTC", "zulu": "UTC",
    "lagos": "Africa/Lagos", "nigeria": "Africa/Lagos",
    "wat": "Africa/Lagos",
    "denver": "America/Denver", "colorado": "America/Denver",
    "london": "Europe/London", "paris": "Europe/Paris",
    "berlin": "Europe/Berlin", "accra": "Africa/Accra",
    "nairobi": "Africa/Nairobi", "johannesburg": "Africa/Johannesburg",
    "newyork": "America/New_York", "new_york": "America/New_York",
    "nyc": "America/New_York", "chicago": "America/Chicago",
    "losangeles": "America/Los_Angeles", "la": "America/Los_Angeles",
    "toronto": "America/Toronto", "dubai": "Asia/Dubai",
    "tokyo": "Asia/Tokyo", "sydney": "Australia/Sydney",
}

_TIME_RE = re.compile(
    r"^(\d{1,2})(?::(\d{2}))?\s*(am|pm)?$", re.IGNORECASE)
_REL_RE = re.compile(r"^([+-])(\d+)\s*(m|min|h|hr|hour|hours)?$",
                     re.IGNORECASE)
_SLOT_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")


class PulseConfigError(ValueError):
    """Owner input that cannot be honoured as typed — plain words."""


def parse_time(raw: str, *, current: str = "") -> str:
    """``HH:MM`` from owner input, or a plain :class:`PulseConfigError`.

    Accepts ``7``, ``07:30``, ``7am``, ``7:30pm`` and relative
    steppers ``+15m`` / ``-1h`` (resolved against ``current`` — the
    button flow's edit mechanism).  Wraps at midnight for steppers.
    """
    text = str(raw or "").strip().lower().replace(" ", "")
    if not text:
        raise PulseConfigError(
            "no time given — type one like 07:00, 7:30pm or 19:45")
    rel = _REL_RE.match(text)
    if rel and text[0] in "+-":
        if not current:
            raise PulseConfigError(
                f"{raw!r} is a relative step — it needs a current "
                "time to step from; type an absolute time like 07:00")
        sign = 1 if rel.group(1) == "+" else -1
        amount = int(rel.group(2))
        unit = (rel.group(3) or "m").lower()
        minutes = amount * 60 if unit.startswith("h") else amount
        base_h, base_m = (int(p) for p in parse_time(current).split(":"))
        total = (base_h * 60 + base_m + sign * minutes) % (24 * 60)
        return f"{total // 60:02d}:{total % 60:02d}"
    match = _TIME_RE.match(text)
    if not match:
        raise PulseConfigError(
            f"can't read {raw!r} as a time — use 07:00, 7:30pm or "
            "19:45 (24-hour or am/pm)")
    hour = int(match.group(1))
    minute = int(match.group(2) or 0)
    meridiem = match.group(3)
    if meridiem:
        if not 1 <= hour <= 12:
            raise PulseConfigError(
                f"{raw!r}: with am/pm the hour must be 1-12 — "
                "drop the am/pm for 24-hour time")
        if meridiem == "pm" and hour != 12:
            hour += 12
        elif meridiem == "am" and hour == 12:
            hour = 0
    if hour > 23:
        raise PulseConfigError(
            f"{raw!r}: hour {hour} doesn't exist — hours run 0-23 "
            "(or 1-12 with am/pm)")
    if minute > 59:
        raise PulseConfigError(
            f"{raw!r}: minute {minute} doesn't exist — minutes "
            "run 0-59")
    return f"{hour:02d}:{minute:02d}"


def validate_timezone(raw: str) -> str:
    """Canonical IANA name for owner input, or a plain error.

    Friendly aliases (``lagos``, ``denver``, ``utc``…) resolve;
    anything else must be a real IANA zone — a typo'd zone must
    never silently become a fixed offset.
    """
    text = str(raw or "").strip()
    # Owner keyword form: "tz Africa/Lagos" / "timezone Africa/Lagos"
    # (e.g. `set morning time 07:00 tz Africa/Lagos`) — the keyword
    # names the field, it is not part of the zone.
    head, _, tail = text.partition(" ")
    if head.lower() in ("tz", "timezone") and tail.strip():
        text = tail.strip()
    if not text:
        raise PulseConfigError(
            "no timezone given — type one like Africa/Lagos, "
            "America/Denver or UTC")
    alias = _TZ_ALIASES.get(text.lower().replace(" ", ""))
    candidate = alias or text
    try:
        from zoneinfo import ZoneInfo

        ZoneInfo(candidate)
    except Exception:
        raise PulseConfigError(
            f"unknown timezone {raw!r} — use an IANA name like "
            "Africa/Lagos, America/Denver, Europe/London or UTC") from None
    return candidate


def slugify_slot(raw: str) -> str:
    """A slot id from owner input (``Gym Brief`` -> ``gym-brief``)."""
    text = re.sub(r"[^a-z0-9]+", "-",
                  str(raw or "").strip().lower()).strip("-")
    if not text or not _SLOT_RE.match(text):
        raise PulseConfigError(
            f"can't use {raw!r} as a slot name — letters, numbers "
            "and dashes, starting with a letter (e.g. gym-brief)")
    if text in ("all", "status", "config", "run", "set", "add",
                "remove", "rename", "catchup", "stories", "owner",
                "edit", "group", "cancel"):
        raise PulseConfigError(
            f"{text!r} is a /pulse command word — pick another "
            "slot name")
    return text


def parse_bool(raw: str, *, what: str = "that") -> bool:
    text = str(raw or "").strip().lower()
    if text in ("on", "yes", "true", "1", "enable", "enabled"):
        return True
    if text in ("off", "no", "false", "0", "disable", "disabled"):
        return False
    raise PulseConfigError(
        f"can't read {raw!r} for {what} — use on or off")


def parse_policy(raw: str) -> str:
    """Canonical catch-up policy: ``skip`` | ``catchup`` | ``window:<h>``."""
    text = str(raw or "").strip().lower().replace(" ", "")
    if text in ("skip", "never", "off"):
        return "skip"
    if text in ("catchup", "catch-up", "run", "late", "always"):
        return "catchup"
    match = re.match(r"^window:?(\d+(?:\.\d+)?)h?$", text)
    if match:
        hours = float(match.group(1))
        if hours <= 0 or hours > 24 * 7:
            raise PulseConfigError(
                f"window {raw!r}: hours must be between 0 and 168")
        return f"window:{hours:g}"
    raise PulseConfigError(
        f"unknown catch-up policy {raw!r} — use skip (never fire "
        "late), catchup (run a missed slot late), or window:6 "
        "(run late only within 6 hours)")


# ── durable store (pulse_prefs.json, owner edits) ────────────────────

def load_store(workspace_dir: str | Path | None,
               on_error: Any = None) -> dict[str, Any]:
    """The prefs document ({} when absent/corrupt — never raises).

    A corrupt document is "no edits" for flow, but it is still a
    failure the owner should see: ``on_error(exc)`` (the caller's
    failure-ledger recorder) hears about it instead of the parse
    error vanishing here (wave 16)."""
    if not workspace_dir:
        return {}
    path = Path(workspace_dir) / "pulse_prefs.json"
    try:
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
    except Exception as exc:  # noqa: BLE001 — corrupt = "no edits"
        if on_error is not None:
            on_error(exc)
        return {}
    return {}


def save_store(workspace_dir: str | Path, data: dict[str, Any]) -> Path:
    """Atomic save of the prefs document; returns the path."""
    path = Path(workspace_dir) / "pulse_prefs.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent),
                               prefix=".pulse_prefs.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, sort_keys=True)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


# ── tz math ──────────────────────────────────────────────────────────

def _tzinfo(name: str) -> Any:
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(name)
    except Exception:  # noqa: BLE001
        from .timezone import FixedOffset

        return FixedOffset(60, f"{name} (fixed)")


def next_run_utc(hhmm: str, tz_name: str,
                 now: datetime | None = None) -> datetime:
    """Next fire instant (aware UTC), strictly after ``now``.

    DST gaps shift forward to the first real instant and folds take
    the first occurrence — :func:`fire_at_local`'s contract.
    """
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    hour, minute = (int(p) for p in parse_time(hhmm).split(":"))
    tz = _tzinfo(tz_name)
    today = now.astimezone(tz).date()
    for offset in (0, 1, 2):
        candidate = fire_at_local(hour, tz, minute=minute,
                                  on_date=today + timedelta(days=offset))
        if candidate > now:
            return candidate
    return fire_at_local(hour, tz, minute=minute,
                         on_date=today + timedelta(days=3))


def last_due_utc(hhmm: str, tz_name: str,
                 now: datetime | None = None) -> datetime:
    """Most recent scheduled instant at or before ``now`` (UTC)."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    hour, minute = (int(p) for p in parse_time(hhmm).split(":"))
    tz = _tzinfo(tz_name)
    today = now.astimezone(tz).date()
    for offset in (0, -1, -2):
        candidate = fire_at_local(hour, tz, minute=minute,
                                  on_date=today + timedelta(days=offset))
        if candidate <= now:
            return candidate
    return fire_at_local(hour, tz, minute=minute,
                         on_date=today - timedelta(days=3))


def staleness(*, hhmm: str, tz_name: str, enabled: bool,
              last_ts: float = 0.0, last_delivered: bool = False,
              now: datetime | None = None,
              grace_s: float = 3600.0) -> dict[str, Any]:
    """Health verdict for one slot: stale? missed how many? next?

    Stale = enabled, the last due is past the grace window, and no
    delivery covers it.  A run that happened but delivered nothing
    does not cover its due — the owner never got the briefing.
    """
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    due = last_due_utc(hhmm, tz_name, now)
    nxt = next_run_utc(hhmm, tz_name, now)
    covered = bool(last_ts and last_delivered
                   and last_ts >= due.timestamp() - grace_s)
    overdue_s = now.timestamp() - due.timestamp()
    stale = bool(enabled and not covered and overdue_s > grace_s)
    missed: int | None = None
    if stale:
        if last_ts and last_delivered:
            missed = max(1, int((due.timestamp() - last_ts) // 86400) + 1
                         if last_ts < due.timestamp() - 86400 else 1)
        else:
            missed = None  # never delivered — count honestly unknown
    return {
        "stale": stale,
        "missed": missed,
        "covered": covered,
        "last_due_utc": due.isoformat(),
        "next_run_utc": nxt.isoformat(),
        "overdue_s": int(max(0.0, overdue_s)),
        "last_age_s": (int(now.timestamp() - last_ts)
                       if last_ts else None),
    }


def catchup_decision(policy: str, *, due_ts: float, now_ts: float,
                     explicit: bool = False) -> tuple[bool, str]:
    """(run_late?, reason) for a missed slot under ``policy``."""
    lateness = max(0.0, now_ts - due_ts)
    if explicit:
        return True, "explicit catch-up — the owner asked for it"
    canonical = parse_policy(policy or "skip")
    if canonical == "catchup":
        return True, (f"catch-up policy=catchup — running "
                      f"{int(lateness)}s late")
    if canonical.startswith("window:"):
        hours = float(canonical.split(":", 1)[1])
        if lateness <= hours * 3600:
            return True, (f"catch-up policy={canonical} — "
                          f"{int(lateness)}s late, inside the window")
        return False, (f"missed: skipped — {int(lateness)}s late, "
                       f"outside the {canonical} catch-up window; "
                       "next firing stays on the clock")
    return False, (f"missed: skipped — {int(lateness)}s late, not "
                   "fired (catch-up policy=skip; /pulse catchup runs "
                   "it now, /pulse policy catchup changes this)")


# ── owner edits (pure store mutation) ────────────────────────────────

def apply_edit(store: dict[str, Any], *, builtin_ids: set[str],
               current: dict[str, dict[str, Any]],
               verb: str, args: list[str]) -> tuple[str, list[str]]:
    """Apply one owner edit to ``store`` (mutated in place).

    ``current`` is the effective slot map (id -> prefs) so relative
    steps and validation read the live values.  Returns
    ``(message, changed_slot_ids)``; raises :class:`PulseConfigError`
    with a plain message on bad input — the store is left untouched
    in that case (validate first, mutate after).
    """
    slots: dict[str, Any] = store.setdefault("slots", {})
    removed: list[str] = store.setdefault("removed_slots", [])
    verb = (verb or "").strip().lower()
    args = [str(a) for a in (args or [])]

    def _known(slot: str) -> str:
        slot_id = slugify_slot(slot)
        if slot_id not in current:
            raise PulseConfigError(
                f"no slot called {slot!r} — slots: "
                f"{', '.join(current) or '(none)'}; "
                f"/pulse add {slot_id} 07:00 creates one")
        return slot_id

    def _entry(slot_id: str) -> dict[str, Any]:
        entry = slots.get(slot_id)
        if not isinstance(entry, dict):
            entry = {}
            slots[slot_id] = entry
        return entry

    if verb == "set":
        if len(args) < 3:
            raise PulseConfigError(
                "usage: /pulse set <slot> time 07:00 [timezone] · "
                "/pulse set <slot> timezone Africa/Lagos · "
                "/pulse set <slot> voice on|off · "
                "/pulse set <slot> on|off · "
                "/pulse set owner timezone Africa/Lagos")
        if args[0].lower() == "owner":
            if len(args) >= 3 and args[1].lower() in ("timezone", "tz"):
                tz = validate_timezone(" ".join(args[2:]))
                store["owner_timezone"] = tz
                return (f"owner timezone set to {tz} — status and "
                        "next-run times now render in it", [])
            raise PulseConfigError(
                "usage: /pulse set owner timezone Africa/Lagos")
        slot_id = _known(args[0])
        field = args[1].lower()
        cur = current[slot_id]
        if field == "time":
            new_time = parse_time(args[2], current=str(cur.get("time", "")))
            tz = (validate_timezone(" ".join(args[3:]))
                  if len(args) > 3 else None)
            entry = _entry(slot_id)
            entry["time"] = new_time
            if tz:
                entry["timezone"] = tz
            where = tz or cur.get("timezone") or OWNER_TZ_DEFAULT
            return (f"{slot_id} now fires daily at {new_time} {where}",
                    [slot_id])
        if field in ("timezone", "tz"):
            tz = validate_timezone(" ".join(args[2:]))
            _entry(slot_id)["timezone"] = tz
            return (f"{slot_id} timezone set to {tz} "
                    f"(daily {cur.get('time')} {tz})", [slot_id])
        if field == "voice":
            on = parse_bool(args[2], what=f"{slot_id} voice")
            _entry(slot_id)["voice"] = on
            return (f"{slot_id} voice {'on' if on else 'off'}",
                    [slot_id])
        if field in ("enabled", "on", "off"):
            raw = args[2] if field == "enabled" else field
            on = parse_bool(raw, what=f"{slot_id} enabled")
            _entry(slot_id)["enabled"] = on
            return (f"{slot_id} {'on' if on else 'off'}", [slot_id])
        if field in ("policy", "catchup", "catchup-policy"):
            policy = parse_policy(args[2])
            _entry(slot_id)["catchup"] = policy
            return (f"{slot_id} catch-up policy: {policy}", [slot_id])
        raise PulseConfigError(
            f"can't set {field!r} on a slot — settable: time, "
            "timezone, voice, on/off, policy")

    if verb in ("on", "off", "enable", "disable"):
        if not args:
            raise PulseConfigError(f"usage: /pulse {verb} <slot>")
        slot_id = _known(args[0])
        on = verb in ("on", "enable")
        _entry(slot_id)["enabled"] = on
        return f"{slot_id} {'on' if on else 'off'}", [slot_id]

    if verb == "voice":
        if len(args) < 2:
            raise PulseConfigError("usage: /pulse voice <slot> on|off")
        slot_id = _known(args[0])
        on = parse_bool(args[1], what=f"{slot_id} voice")
        _entry(slot_id)["voice"] = on
        return f"{slot_id} voice {'on' if on else 'off'}", [slot_id]

    if verb == "add":
        if len(args) < 2:
            raise PulseConfigError(
                "usage: /pulse add <name> <time> [timezone] [voice] "
                "— e.g. /pulse add gym-brief 05:30 Africa/Lagos voice")
        slot_id = slugify_slot(args[0])
        if slot_id in current:
            raise PulseConfigError(
                f"slot {slot_id!r} already exists — "
                f"/pulse set {slot_id} time … retimes it")
        new_time = parse_time(args[1])
        rest = [a for a in args[2:]]
        voice = any(a.lower() == "voice" for a in rest)
        tz_words = [a for a in rest if a.lower() != "voice"]
        tz = (validate_timezone(" ".join(tz_words)) if tz_words
              else str(store.get("owner_timezone") or OWNER_TZ_DEFAULT))
        entry = _entry(slot_id)
        entry.update({"time": new_time, "timezone": tz,
                      "enabled": True, "voice": voice,
                      "title": slot_id.replace("-", " ").title(),
                      "custom": True})
        if slot_id in removed:
            removed.remove(slot_id)
        return (f"added slot {slot_id}: daily {new_time} {tz}, "
                f"voice {'on' if voice else 'off'}", [slot_id])

    if verb in ("remove", "delete", "rm"):
        if not args:
            raise PulseConfigError("usage: /pulse remove <slot>")
        slot_id = _known(args[0])
        slots.pop(slot_id, None)
        if slot_id in builtin_ids and slot_id not in removed:
            removed.append(slot_id)
        return (f"removed slot {slot_id} "
                f"(/pulse add {slot_id} <time> brings it back)",
                [slot_id])

    if verb == "rename":
        if len(args) < 2:
            raise PulseConfigError(
                "usage: /pulse rename <slot> <new display name>")
        slot_id = _known(args[0])
        title = " ".join(args[1:]).strip()
        if not title:
            raise PulseConfigError("rename needs a new display name")
        _entry(slot_id)["title"] = title
        return (f"{slot_id} renamed to {title!r} "
                f"(commands still use /pulse … {slot_id})", [slot_id])

    if verb in ("policy", "catchup-policy"):
        # /pulse policy <policy>            -> global
        # /pulse policy <slot> <policy>     -> per-slot
        if not args:
            raise PulseConfigError(
                "usage: /pulse policy skip|catchup|window:6 "
                "[or /pulse policy <slot> <policy>]")
        if len(args) >= 2 and slugify_slot(args[0]) in current:
            slot_id = slugify_slot(args[0])
            policy = parse_policy(args[1])
            _entry(slot_id)["catchup"] = policy
            return f"{slot_id} catch-up policy: {policy}", [slot_id]
        policy = parse_policy(args[0])
        store["catchup_policy"] = policy
        return (f"catch-up policy for all slots: {policy} "
                "(per-slot overrides still win)", list(current))

    raise PulseConfigError(
        f"unknown pulse edit {verb!r} — set, add, remove, rename, "
        "voice, on, off, policy")


# ── per-group scopes: group slots never touch owner slots ───────────
#
# Wave-17: a group gets its OWN pulse slots (its admins edit them in
# the room) without any path into the owner's slots, timezone or
# policy.  The store document gains one subtree per group:
# ``groups: {<group_key>: {slots, removed_slots, timezone,
# catchup_policy}}`` — the same shape apply_edit already speaks, so
# validation/rendering are one truth for both scopes.  Scope strings
# are "owner" or "group:<group_key>" where group_key is the chat key
# ("telegram-bot:-100123"); anything else is a plain error, never a
# silent fallthrough to owner (that fallthrough would BE the leak).

def normalize_scope(scope: str | None) -> str:
    """Canonical scope: ``owner`` or ``group:<group_key>``."""
    text = str(scope or "owner").strip()
    if text in ("", "owner", "private"):
        return "owner"
    if text.startswith("group:") and text[len("group:"):].strip():
        return "group:" + text[len("group:"):].strip()
    raise PulseConfigError(
        f"unknown pulse scope {scope!r} — 'owner' or "
        "'group:<chat key>'")


def scope_kind(scope: str | None) -> str:
    return "group" if normalize_scope(scope).startswith("group:") \
        else "owner"


def scoped_store(store: dict[str, Any], scope: str | None, *,
                 create: bool = False) -> dict[str, Any]:
    """The store subtree one scope may read/write — and only it.

    Owner scope is the document root (legacy shape, byte-identical
    behaviour).  Group scope is ``store["groups"][key]``; with
    ``create=False`` a missing group reads as an empty subtree
    WITHOUT materialising it (a status peek must not write state).
    The group's reference timezone lives under ``timezone`` and is
    aliased to ``owner_timezone`` in the returned view so
    apply_edit's add/set-owner paths speak one vocabulary;
    :func:`apply_scoped_edit` folds the alias back after an edit.
    """
    canonical = normalize_scope(scope)
    if canonical == "owner":
        return store
    key = canonical[len("group:"):]
    groups = store.get("groups")
    if not isinstance(groups, dict):
        if not create:
            return {}
        groups = {}
        store["groups"] = groups
    sub = groups.get(key)
    if not isinstance(sub, dict):
        if not create:
            return {}
        sub = {}
        groups[key] = sub
    if sub.get("timezone") and not sub.get("owner_timezone"):
        sub["owner_timezone"] = sub["timezone"]
    return sub


def apply_scoped_edit(store: dict[str, Any], *, scope: str | None,
                      builtin_ids: set[str],
                      current: dict[str, dict[str, Any]],
                      verb: str, args: list[str],
                      ) -> tuple[str, list[str]]:
    """apply_edit inside one scope; other scopes are unreachable.

    A group edit that names the owner timezone edits the GROUP's
    reference timezone (and says so) — it can never rewrite the
    owner's.  Validation failure leaves every scope untouched:
    apply_edit validates before mutating, and a failed first group
    edit does not leave an empty group subtree behind.
    """
    canonical = normalize_scope(scope)
    if canonical == "owner":
        return apply_edit(store, builtin_ids=builtin_ids,
                          current=current, verb=verb, args=args)
    key = canonical[len("group:"):]
    existed = isinstance((store.get("groups") or {}).get(key), dict)
    sub = scoped_store(store, canonical, create=True)
    try:
        message, changed = apply_edit(
            sub, builtin_ids=builtin_ids, current=current,
            verb=verb, args=args)
    except BaseException:
        if not existed and not sub:
            (store.get("groups") or {}).pop(key, None)
            if not store.get("groups"):
                store.pop("groups", None)
        raise
    if sub.get("owner_timezone"):
        sub["timezone"] = sub.pop("owner_timezone")
        message = message.replace(
            "owner timezone set to", "group timezone set to")
    return message, changed


# ── renders: status (health) vs config (editable) — never one shape ──

def _fmt_instant(iso_utc: str, owner_tz: str) -> str:
    try:
        instant = datetime.fromisoformat(iso_utc)
    except ValueError:
        return iso_utc or "—"
    local = instant.astimezone(_tzinfo(owner_tz))
    return (f"{local.strftime('%Y-%m-%d %H:%M')} {owner_tz} "
            f"({instant.strftime('%H:%M')} UTC)")


def _age_text(age_s: int | None) -> str:
    if age_s is None:
        return "never"
    if age_s < 3600:
        return f"{max(0, age_s // 60)}m ago"
    if age_s < 86400:
        return f"{age_s // 3600}h ago"
    return f"{age_s // 86400}d ago"


def render_status(rows: list[dict[str, Any]], *, owner_tz: str,
                  model_state: str = "",
                  now: datetime | None = None,
                  scope_label: str = "") -> str:
    """HEALTH render: last/next per slot, stale flags, job + model.

    Deliberately shares no line shape with :func:`render_config` —
    the command-truth audit fails if these ever converge.
    """
    now = now or datetime.now(timezone.utc)
    _scope = f" [{scope_label}]" if scope_label else ""
    lines = [f"💓 Pulse status{_scope} — health "
             f"({'group' if scope_label else 'owner'} "
             f"timezone {owner_tz})"]
    if model_state:
        lines.append(f"model: {model_state}")
    stale_names = []
    for row in rows:
        health = staleness(
            hhmm=str(row.get("time") or "06:00"),
            tz_name=str(row.get("timezone") or owner_tz),
            enabled=bool(row.get("enabled", True)),
            last_ts=float(row.get("last_ts") or 0),
            last_delivered=bool(row.get("last_delivered")),
            now=now)
        if health["stale"]:
            stale_names.append(str(row.get("id")))
        state = ("⚠ STALE" if health["stale"]
                 else "on" if row.get("enabled", True) else "off")
        last = _age_text(health["last_age_s"])
        if row.get("last_ts"):
            last += (" delivered" if row.get("last_delivered")
                     else " NOT delivered")
        job = row.get("job_state") or ""
        lines.append(
            f"• {row.get('id')} [{state}] last run: {last}; "
            f"next: {_fmt_instant(health['next_run_utc'], owner_tz)}"
            + (f"; job: {job}" if job else ""))
        if health["stale"]:
            missed = health["missed"]
            lines.append(
                f"    missed {missed if missed is not None else 'several'}"
                f" scheduled run(s) — last due "
                f"{_fmt_instant(health['last_due_utc'], owner_tz)}; "
                f"/pulse catchup {row.get('id')} runs it now, "
                f"/pulse policy catchup stops this recurring")
    if stale_names:
        lines.append(
            f"⚠ {len(stale_names)} slot(s) stale: "
            f"{', '.join(stale_names)} — enabled but not delivering. "
            "That is a fault, not a schedule.")
    elif rows:
        lines.append("all enabled slots are delivering on schedule.")
    return "\n".join(lines)


def render_config(rows: list[dict[str, Any]], *, owner_tz: str,
                  global_policy: str = "skip",
                  scope_label: str = "",
                  command_prefix: str = "/pulse") -> str:
    """CONFIG render: the editable settings + how to change each.

    Every line is a setting the owner can change, with the exact
    command that changes it.  No health/last-run data lives here —
    that is status's job, and the two must never read the same.
    """
    _scope = f" [{scope_label}]" if scope_label else ""
    _who = "group" if scope_label else "owner"
    lines = [f"⚙️ Pulse config{_scope} — editable settings "
             f"({_who} timezone {owner_tz}; "
             f"{command_prefix} set owner timezone <zone> "
             "changes it)",
             f"catch-up policy (all slots): {global_policy} — "
             f"{command_prefix} policy skip|catchup|window:6"]
    for row in rows:
        slot = row.get("id")
        title = row.get("title") or slot
        lines.append(
            f"• {slot} ({title}): daily {row.get('time')} "
            f"{row.get('timezone')}, "
            f"{'on' if row.get('enabled', True) else 'off'}, "
            f"voice {'on' if row.get('voice') else 'off'}, "
            f"catch-up {row.get('catchup') or global_policy}")
        lines.append(
            f"    edit: {command_prefix} set {slot} time 07:00 "
            f"[timezone] · {command_prefix} edit {slot} time "
            f"(type the answer) · {command_prefix} set {slot} "
            f"timezone Africa/Lagos · {command_prefix} voice "
            f"{slot} on|off · {command_prefix} on|off {slot} · "
            f"{command_prefix} rename {slot} <name> · "
            f"{command_prefix} remove {slot}")
    lines.append(f"add a slot: {command_prefix} add <name> <time> "
                 f"[timezone] [voice] — e.g. {command_prefix} add "
                 "gym-brief 05:30 Africa/Lagos voice")
    lines.append(f"health/last/next runs: {command_prefix} status")
    return "\n".join(lines)


def config_buttons(rows: list[dict[str, Any]], *,
                   command_prefix: str = "pulse") -> list[list[tuple[str, str]]]:
    """Button rows that EDIT: time steppers + toggles per slot.

    Each tap runs a real ``/pulse set …`` command and the config
    message re-renders in place (session ``pulse-config``), so the
    owner sees the change land.  Callback payloads stay inside the
    47-byte budget.
    """
    out: list[list[tuple[str, str]]] = []
    for row in rows[:6]:
        slot = str(row.get("id"))
        voice_next = "off" if row.get("voice") else "on"
        enabled_next = "off" if row.get("enabled", True) else "on"
        p = command_prefix
        out.append([
            (f"⏰ {slot} −1h", f"{p} set {slot} time -1h"),
            (f"{slot} −15m", f"{p} set {slot} time -15m"),
            (f"{slot} +15m", f"{p} set {slot} time +15m"),
            (f"{slot} +1h", f"{p} set {slot} time +1h"),
        ])
        out.append([
            (f"✏️ {slot} time…", f"{p} edit {slot} time"),
            (f"✏️ {slot} timezone…", f"{p} edit {slot} timezone"),
            (f"🎙 {slot} voice {voice_next}",
             f"{p} voice {slot} {voice_next}"),
            (f"{'⏸' if enabled_next == 'off' else '▶️'} {slot} "
             f"{enabled_next}", f"{p} {enabled_next} {slot}"),
            (f"▶ run {slot}", f"{p} run {slot}"),
        ])
    out.append([("💓 Pulse status", f"{command_prefix} status"),
                ("⚙️ Pulse config", f"{command_prefix} config")])
    return out


def status_buttons(rows: list[dict[str, Any]], *,
                   command_prefix: str = "pulse") -> list[list[tuple[str, str]]]:
    """Status buttons: run/catch-up/config — distinct from config's."""
    out: list[list[tuple[str, str]]] = []
    stale = [r for r in rows if r.get("stale")]
    for row in stale[:4]:
        slot = str(row.get("id"))
        out.append([(f"↩ catch up {slot}",
                     f"{command_prefix} catchup {slot}"),
                    (f"▶ run {slot} now",
                     f"{command_prefix} run {slot}")])
    out.append([("⚙️ Pulse config", f"{command_prefix} config"),
                ("↻ refresh status", f"{command_prefix} status")])
    return out
