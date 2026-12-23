"""Pulse free-text button edit flow: button -> prompt -> typed answer.

Wave-14 gave slots steppers (+15m/+1h) and typed commands, but a
button could not ask "what time?" and take the owner's next plain
message as the answer — the one interaction every chat UI expects.
This specialist is that conversation state machine, pure and
testable, composed into the one system:

- **Button arms, free text answers.** ``pulse edit <slot> <field>``
  (the ✏️ buttons in :func:`nomorals.pulses.slots.config_buttons`)
  calls :meth:`PulseEditFlow.begin`; the prompt names the slot,
  the current value, examples, the reference timezone the answer
  is read in, and how to cancel.  The actor's next non-command
  message in the SAME chat+scope is parsed/validated and turned
  into the exact ``apply_edit`` verb/args the typed command would
  have produced — one edit truth, two entrances.
- **Owner timezone.** A bare time ("7:30pm") is read in the
  reference timezone (the owner's, or the group's for group
  slots).  When the slot lives in another zone the wall time is
  converted to the slot's zone for the next occurrence, and the
  summary says both — never a silent offset.  An explicit zone
  in the answer ("19:45 Africa/Lagos", "7am lagos") wins and
  becomes the slot's timezone.
- **Cancel / timeout / retry.** ``cancel`` (and friends) drops
  the pending edit untouched; a pending edit expires after the
  TTL (default 5 min, owner-extensible) and a late answer is
  told it expired instead of being applied to a stale slot;
  invalid answers keep the flow armed with a plain error and a
  retry prompt — failures teach (attempts are counted and the
  outcome recorder hears true labels), they never half-apply.
- **Isolation.** Pending state is keyed by (scope, chat, actor):
  another member's message in the same group never consumes the
  admin's edit, the same actor in another chat never consumes
  it, and a group-scope edit can never land on owner slots (the
  scope rides the pending record into ``apply_scoped_edit``).
  Slash commands never consume a pending edit — typing a command
  is not an answer.

Nothing here fires or delivers a pulse; ``agents.morning_pulse``
owns applying the parsed edit durably and re-registering jobs.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from .slots import (PulseConfigError, parse_bool, parse_policy,
                    parse_time, validate_timezone)
from .timezone import fire_at_local

__all__ = [
    "EDIT_FIELDS",
    "CANCEL_WORDS",
    "DEFAULT_TTL_S",
    "PendingEdit",
    "PulseEditFlow",
    "is_cancel",
    "parse_free_text",
    "render_prompt",
]

#: Fields a button can ask about, in prompt order.
EDIT_FIELDS = ("time", "timezone", "voice", "enabled", "policy",
               "title")

CANCEL_WORDS = frozenset({
    "cancel", "stop", "nevermind", "never mind", "abort", "quit",
    "forget it", "leave it", "no change", "keep it", "✖", "❌",
})

DEFAULT_TTL_S = 300.0

_FIELD_ALIASES = {
    "time": "time", "when": "time", "at": "time",
    "timezone": "timezone", "tz": "timezone", "zone": "timezone",
    "voice": "voice", "audio": "voice",
    "enabled": "enabled", "on": "enabled", "off": "enabled",
    "switch": "enabled",
    "policy": "policy", "catchup": "policy",
    "catch-up": "policy",
    "title": "title", "name": "title", "rename": "title",
}

_EXAMPLES = {
    "time": "07:00, 7:30pm, 19:45 Africa/Lagos, +15m",
    "timezone": "Africa/Lagos, lagos, America/Denver, UTC",
    "voice": "on or off",
    "enabled": "on or off",
    "policy": "skip, catchup, or window:6",
    "title": "the new display name, e.g. Gym Brief",
}


def normalize_field(raw: str) -> str:
    """Canonical edit field or a plain :class:`PulseConfigError`."""
    field_name = _FIELD_ALIASES.get(str(raw or "").strip().lower())
    if not field_name:
        raise PulseConfigError(
            f"can't edit {raw!r} by button — editable: "
            f"{', '.join(EDIT_FIELDS)}")
    return field_name


def is_cancel(text: str) -> bool:
    return str(text or "").strip().lower().strip(".!") in CANCEL_WORDS


def _convert_wall_time(hhmm: str, *, from_tz: str, to_tz: str,
                       now: datetime) -> str:
    """Wall time read in ``from_tz`` as wall time in ``to_tz``.

    Anchored on the next occurrence so DST offsets are the real
    ones for the day it next fires.
    """
    if from_tz == to_tz:
        return hhmm
    from zoneinfo import ZoneInfo

    hour, minute = (int(p) for p in hhmm.split(":"))
    ref = ZoneInfo(from_tz)
    today = now.astimezone(ref).date()
    instant = fire_at_local(hour, ref, minute=minute, on_date=today)
    if instant <= now:
        instant = fire_at_local(hour, ref, minute=minute,
                                on_date=today + timedelta(days=1))
    return instant.astimezone(ZoneInfo(to_tz)).strftime("%H:%M")


def _parse_time_answer(text: str, *, slot: str,
                       current: dict[str, Any], reference_tz: str,
                       now: datetime) -> tuple[str, list[str], str]:
    raw = str(text or "").strip()
    cleaned = re.sub(r"^(at|set( it)? to|make it|change to)\s+",
                     "", raw, flags=re.IGNORECASE).strip()
    # Explicit zone: trailing token(s) that validate as a timezone
    # ("19:45 Africa/Lagos", "7:30 pm lagos").  Try the longest
    # tail first so "Africa/Lagos" beats a stray last word.
    words = cleaned.split()
    explicit_tz = ""
    time_text = cleaned
    for cut in range(1, len(words)):
        head, tail = " ".join(words[:cut]), " ".join(words[cut:])
        try:
            candidate = validate_timezone(tail)
            parse_time(head, current=str(current.get("time") or ""))
        except PulseConfigError:
            continue
        explicit_tz, time_text = candidate, head
        break
    slot_tz = str(current.get("timezone") or reference_tz)
    if explicit_tz:
        hhmm = parse_time(time_text,
                          current=str(current.get("time") or ""))
        return ("set", [slot, "time", hhmm, explicit_tz],
                f"{slot} will fire daily at {hhmm} {explicit_tz}")
    hhmm = parse_time(time_text,
                      current=str(current.get("time") or ""))
    if time_text.strip()[:1] in "+-":
        # A stepper answer steps the slot's own clock — no zone
        # conversion, exactly like the +15m button.
        return ("set", [slot, "time", hhmm],
                f"{slot} will fire daily at {hhmm} {slot_tz}")
    converted = _convert_wall_time(
        hhmm, from_tz=reference_tz, to_tz=slot_tz, now=now)
    if converted != hhmm:
        return ("set", [slot, "time", converted],
                f"{hhmm} {reference_tz} is {converted} {slot_tz} — "
                f"{slot} will fire daily at {converted} {slot_tz}")
    return ("set", [slot, "time", hhmm],
            f"{slot} will fire daily at {hhmm} {slot_tz}")


def parse_free_text(field_name: str, text: str, *, slot: str,
                    current: dict[str, Any] | None = None,
                    reference_tz: str = "Africa/Lagos",
                    now: datetime | None = None,
                    ) -> tuple[str, list[str], str]:
    """One typed answer -> ``(verb, args, summary)`` for apply_edit.

    Raises :class:`PulseConfigError` with plain words on input
    that cannot be honoured as typed; nothing is mutated here.
    """
    field_name = normalize_field(field_name)
    current = dict(current or {})
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    raw = str(text or "").strip()
    if not raw:
        raise PulseConfigError(
            f"empty answer — type {_EXAMPLES[field_name]}, "
            "or cancel")
    if field_name == "time":
        return _parse_time_answer(
            raw, slot=slot, current=current,
            reference_tz=reference_tz, now=now)
    if field_name == "timezone":
        tz = validate_timezone(raw)
        return ("set", [slot, "timezone", tz],
                f"{slot} timezone will be {tz} "
                f"(daily {current.get('time') or '?'} {tz})")
    if field_name == "voice":
        on = parse_bool(_bool_words(raw), what=f"{slot} voice")
        return ("voice", [slot, "on" if on else "off"],
                f"{slot} voice will be {'on' if on else 'off'}")
    if field_name == "enabled":
        on = parse_bool(_bool_words(raw), what=f"{slot} enabled")
        return ("on" if on else "off", [slot],
                f"{slot} will be {'on' if on else 'off'}")
    if field_name == "policy":
        policy = parse_policy(_policy_words(raw))
        return ("policy", [slot, policy],
                f"{slot} catch-up policy will be {policy}")
    # title
    title = raw.strip(" \"'“”")
    if not title or len(title) > 80:
        raise PulseConfigError(
            "a display name is 1-80 characters — type the name, "
            "or cancel")
    return ("rename", [slot, title],
            f"{slot} will be renamed to {title!r}")


def _bool_words(raw: str) -> str:
    text = re.sub(r"^(turn( it)?|switch( it)?|make it|set( it)? to)\s+",
                  "", raw.strip().lower())
    return {"yes": "on", "yeah": "on", "yep": "on",
            "no": "off", "nope": "off"}.get(text, text)


def _policy_words(raw: str) -> str:
    text = raw.strip().lower()
    text = re.sub(r"^(run|fire) (it )?late$", "catchup", text)
    text = re.sub(r"^never( run late)?$", "skip", text)
    match = re.match(r"^within (\d+(?:\.\d+)?)\s*h(ours?)?$", text)
    if match:
        return f"window:{match.group(1)}"
    return text


@dataclass
class PendingEdit:
    """One armed button edit awaiting its free-text answer."""

    scope: str
    chat_key: str
    actor_id: str
    slot: str
    field: str
    current: dict[str, Any] = field(default_factory=dict)
    reference_tz: str = "Africa/Lagos"
    scope_label: str = ""
    armed_at: float = 0.0
    expires_at: float = 0.0
    attempts: int = 0

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.scope, self.chat_key, self.actor_id)

    def expired(self, now_ts: float) -> bool:
        return now_ts > self.expires_at


def render_prompt(pending: PendingEdit, *, ttl_s: float) -> str:
    """The prompt the button tap answers with."""
    cur = pending.current
    if pending.field == "time":
        now_text = (f"{cur.get('time')} {cur.get('timezone')}"
                    if cur.get("time") else "not set")
    elif pending.field == "timezone":
        now_text = str(cur.get("timezone") or "not set")
    elif pending.field == "voice":
        now_text = "on" if cur.get("voice") else "off"
    elif pending.field == "enabled":
        now_text = "on" if cur.get("enabled", True) else "off"
    elif pending.field == "policy":
        now_text = str(cur.get("catchup") or "skip (default)")
    else:
        now_text = str(cur.get("title") or pending.slot)
    where = f" [{pending.scope_label}]" if pending.scope_label else ""
    tz_note = ""
    if pending.field == "time":
        tz_note = (f"\nTimes are read in {pending.reference_tz} "
                   "unless you name a zone (19:45 Africa/Lagos).")
    minutes = max(1, int(round(ttl_s / 60)))
    return (
        f"✏️ Edit {pending.slot} {pending.field}{where} — "
        f"currently {now_text}.\n"
        f"Reply with the new value ({_EXAMPLES[pending.field]}), "
        f"or type cancel. This prompt expires in {minutes} min."
        f"{tz_note}")


class PulseEditFlow:
    """Armed-edit registry: begin / consume / cancel / expire.

    Thread-safe, per-(scope, chat, actor) isolation, no global
    queue — one actor's armed edit never blocks another's (fast,
    no starvation).  ``record`` is the caller's outcome recorder
    (department learning); failures teach under true labels.
    """

    def __init__(self, *, ttl_s: float = DEFAULT_TTL_S,
                 clock: Callable[[], float] = time.time,
                 record: Callable[..., Any] | None = None) -> None:
        self.ttl_s = float(ttl_s) if ttl_s and ttl_s > 0 \
            else DEFAULT_TTL_S
        self._clock = clock
        self._record = record
        self._lock = threading.Lock()
        self._pending: dict[tuple[str, str, str], PendingEdit] = {}
        self._metrics: dict[str, int] = {}

    # -- observability -------------------------------------------------
    def _count(self, action: str, ok: bool, detail: str = "",
               status: str | None = None) -> None:
        with self._lock:
            self._metrics[action] = self._metrics.get(action, 0) + 1
        if self._record is not None:
            try:
                self._record(action, ok, detail=detail[:160],
                             status=status)
            except Exception:  # noqa: BLE001 — learning fail-open
                pass

    def metrics(self) -> dict[str, Any]:
        with self._lock:
            return {"pending": len(self._pending),
                    "ttl_s": self.ttl_s,
                    "counts": dict(self._metrics)}

    # -- lifecycle ------------------------------------------------------
    def begin(self, *, scope: str, chat_key: str, actor_id: str,
              slot: str, field_name: str,
              current: dict[str, Any] | None = None,
              reference_tz: str = "Africa/Lagos",
              scope_label: str = "") -> dict[str, Any]:
        """Arm an edit (replacing the actor's previous one)."""
        canonical = normalize_field(field_name)
        now_ts = self._clock()
        pending = PendingEdit(
            scope=str(scope or "owner"), chat_key=str(chat_key or ""),
            actor_id=str(actor_id or ""), slot=str(slot),
            field=canonical, current=dict(current or {}),
            reference_tz=reference_tz, scope_label=scope_label,
            armed_at=now_ts, expires_at=now_ts + self.ttl_s)
        with self._lock:
            replaced = pending.key in self._pending
            self._pending[pending.key] = pending
        self._count("edit_flow:begin", True,
                    detail=f"{pending.scope} {slot} {canonical}")
        return {"ok": True, "pending": pending,
                "replaced": replaced,
                "text": render_prompt(pending, ttl_s=self.ttl_s),
                "buttons": [[("✖ Cancel edit",
                              "pulse edit cancel")]]}

    def peek(self, *, scope: str, chat_key: str,
             actor_id: str) -> PendingEdit | None:
        with self._lock:
            return self._pending.get(
                (str(scope or "owner"), str(chat_key or ""),
                 str(actor_id or "")))

    def cancel(self, *, scope: str, chat_key: str,
               actor_id: str) -> dict[str, Any]:
        with self._lock:
            pending = self._pending.pop(
                (str(scope or "owner"), str(chat_key or ""),
                 str(actor_id or "")), None)
        if pending is None:
            return {"status": "none", "ok": False,
                    "text": "no pulse edit is waiting for an answer"}
        self._count("edit_flow:cancel", True,
                    detail=f"{pending.slot} {pending.field}")
        return {"status": "cancelled", "ok": True,
                "pending": pending,
                "text": f"edit cancelled — {pending.slot} "
                        f"{pending.field} unchanged"}

    def sweep_expired(self) -> list[PendingEdit]:
        now_ts = self._clock()
        with self._lock:
            dead = [p for p in self._pending.values()
                    if p.expired(now_ts)]
            for pending in dead:
                self._pending.pop(pending.key, None)
        for pending in dead:
            self._count("edit_flow:timeout", False,
                        detail=f"{pending.slot} {pending.field} "
                               "expired unanswered",
                        status="errored")
        return dead

    def consume(self, text: str, *, scope: str, chat_key: str,
                actor_id: str,
                now: datetime | None = None) -> dict[str, Any]:
        """Offer one message as the answer to an armed edit.

        Returns ``status`` one of ``none`` (nothing armed / a
        slash command — not an answer), ``cancelled``,
        ``expired``, ``invalid`` (still armed, plain error +
        retry), or ``ready`` with the ``verb``/``args`` for
        ``apply_scoped_edit``.  The pending record is consumed
        exactly once on ready/cancel/expire.
        """
        raw = str(text or "")
        pending = self.peek(scope=scope, chat_key=chat_key,
                            actor_id=actor_id)
        if pending is None:
            return {"status": "none", "ok": False}
        if raw.strip().startswith("/"):
            return {"status": "none", "ok": False,
                    "pending": pending}
        now_ts = self._clock()
        if pending.expired(now_ts):
            with self._lock:
                self._pending.pop(pending.key, None)
            self._count("edit_flow:timeout", False,
                        detail=f"{pending.slot} {pending.field} "
                               "answer arrived after expiry",
                        status="errored")
            return {"status": "expired", "ok": False,
                    "pending": pending,
                    "text": f"that edit prompt expired — "
                            f"{pending.slot} {pending.field} is "
                            "unchanged; tap ✏️ again to retry"}
        if is_cancel(raw):
            return self.cancel(scope=scope, chat_key=chat_key,
                               actor_id=actor_id)
        try:
            verb, args, summary = parse_free_text(
                pending.field, raw, slot=pending.slot,
                current=pending.current,
                reference_tz=pending.reference_tz, now=now)
        except PulseConfigError as exc:
            with self._lock:
                pending.attempts += 1
                attempts = pending.attempts
            self._count("edit_flow:invalid", False,
                        detail=f"{pending.slot} {pending.field}: "
                               f"{exc}", status="errored")
            return {"status": "invalid", "ok": False,
                    "pending": pending, "attempts": attempts,
                    "text": f"{exc}\nReply with "
                            f"{_EXAMPLES[pending.field]}, "
                            "or type cancel."}
        with self._lock:
            self._pending.pop(pending.key, None)
        self._count("edit_flow:ready", True,
                    detail=f"{pending.slot} {pending.field}: "
                           f"{summary}")
        return {"status": "ready", "ok": True, "pending": pending,
                "verb": verb, "args": args, "summary": summary}
