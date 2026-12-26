"""Focus service + chat surface — deep-work sessions, drivable by Devon.

Census #20 (base 4f0beb8): ``nomorals/focus`` had chat (``/focus``)
and CLI (``nm focus``) twins, and the brain tool ``focus_mix``
could assemble/play mixes — but no brain tool could start, pause,
resume, stop or even read a focus session, and
``FocusTimer.interrupt()`` had no verb anywhere (chat, CLI or brain).
This module is the organ-side half of that wiring: a service
delegating the existing :class:`FocusTimer` (never duplicating it),
a designed ``/focus`` session handler, and button data. The CLI twin
and the brain tool (``focus``) delegate here too, so chat / CLI /
brain run one implementation over one timer at
``<home>/data/focus.json``. Mixes stay where they belong — the
``focus_mix`` tool and ``/focus mix`` — this surface links sessions
to mixes, it does not re-implement them.

Week / month reviews render through the same composer chat uses
(``reviews.review`` wrapping the focus builder), never a second
copy, over the same three ledgers (commitments, decisions, focus).

Caps: none by default. ``NM_FOCUS_MAX_LIST`` bounds per-label
rendering only when set to a positive integer; ``0``/unset =
unlimited. Truncation is always reported, never silent.
"""

from __future__ import annotations

import datetime as _dt
import os
import time
from pathlib import Path
from typing import Any

from ..core.limits import register_cap
from .sessions import FocusTimer, format_duration

__all__ = [
    "FocusService",
    "handle_focus_command",
    "buttons_for_focus",
    "render_frame",
    "copyable",
    "FOCUS_VERBS",
]

FOCUS_VERBS = ("start", "pause", "resume", "stop", "interrupt",
               "status", "today", "week", "month", "help")


# Registration only (slice 33): _env_cap() already reads this knob
# at call time; 0 (the default) = list every focus session.
register_cap("NM_FOCUS_MAX_LIST", 0, area="focus",
             what="most focus sessions shown by the focus list action (0 = unlimited)")


def _env_cap(name: str) -> int:
    """Positive env cap, else 0 = unlimited (the default)."""
    try:
        return max(0, int(os.environ.get(name, "0") or 0))
    except ValueError:
        return 0


def _capped(rows: list, cap: int) -> tuple[list, bool]:
    if cap and len(rows) > cap:
        return rows[:cap], True
    return rows, False


def copyable(command: str) -> str:
    """One command in its own copyable span (house code span)."""
    cmd = command.strip()
    if not cmd.startswith("/"):
        cmd = "/" + cmd
    return f"`{cmd}`"


def render_frame(title: str, lines: list[str], *,
                 commands: list[str] | None = None) -> str:
    """Designed frame: bold header, divider, copyable commands."""
    out = [f"🎯 𝗙𝗢𝗖𝗨𝗦 — {title}", "━" * 24]
    out.extend(lines)
    if commands:
        out.append("─" * 24)
        out.extend(copyable(c) for c in commands)
    return "\n".join(out)


def buttons_for_focus(view: str = "status",
                      active: Any = None) -> list[list[tuple[str, str]]]:
    """Inline-button data: (label, callback) rows for the live session.

    ``active`` is a FocusSession or the service's status dict (or
    None when idle).
    """
    if active is None:
        return [[("▶️ Start focus", "focus start")],
                [("📊 Today", "focus today"),
                 ("📝 Week review", "focus week")]]
    state = (active.get("status") if isinstance(active, dict)
             else getattr(active, "status", ""))
    if state == "paused":
        return [[("▶️ Resume", "focus resume"),
                 ("⏹️ Stop", "focus stop")],
                [("📊 Today", "focus today")]]
    return [[("⏸️ Pause", "focus pause"),
             ("⏹️ Stop", "focus stop")],
            [("⚡ Log interruption", "focus interrupt"),
             ("📊 Today", "focus today")]]


def _today_bounds(now: float) -> tuple[float, float]:
    start = _dt.datetime.fromtimestamp(now).replace(
        hour=0, minute=0, second=0, microsecond=0).timestamp()
    return start, now


class FocusService:
    """Focus sessions over one timer.

    ``home`` is the owner's home dir; ``path`` overrides the timer
    file outright (tests); ``timer`` injects a ready timer.
    """

    def __init__(self, home: Any = None, path: str | None = None,
                 timer: FocusTimer | None = None) -> None:
        self.home = Path(home) if home is not None else None
        if timer is not None:
            self._timer = timer
        elif path is not None:
            self._timer = FocusTimer(str(path))
        elif self.home is not None:
            self._timer = FocusTimer(
                str(self.home / "data" / "focus.json"))
        else:
            self._timer = FocusTimer()

    @property
    def timer(self) -> FocusTimer:
        return self._timer

    # ── session lifecycle (one implementation for chat/CLI/brain) ──
    def start(self, label: str = "", *, mix_id: str = "",
              mix_title: str = "") -> Any:
        return self._timer.start(label=label, mix_id=mix_id,
                                 mix_title=mix_title)

    def pause(self, session_id: str | None = None) -> Any:
        return self._timer.pause(session_id)

    def resume(self, session_id: str | None = None) -> Any:
        return self._timer.resume(session_id)

    def stop(self, note: str = "",
             session_id: str | None = None) -> Any:
        return self._timer.stop(session_id, note=note)

    def interrupt(self, note: str = "",
                  session_id: str | None = None) -> Any:
        """Log an interruption without stopping the session.

        Census #20: this existed on the timer with no verb anywhere.
        """
        return self._timer.interrupt(session_id, note=note)

    def attach_mix(self, mix_id: str, mix_title: str = "",
                   session_id: str | None = None) -> Any:
        return self._timer.attach_mix(session_id, mix_id, mix_title)

    def status(self) -> dict[str, Any]:
        """Live session + today's totals, one dict."""
        now = time.time()
        start, _ = _today_bounds(now)
        today = self._timer.summary(start=start, end=now)
        active = self._timer.active()
        return {
            "active": active.to_dict() if active is not None else None,
            "state": (active.status if active is not None else "idle"),
            "elapsed_seconds": (active.elapsed(now) if active is not None
                                else 0.0),
            "today": today,
            "store_corrupt": bool(self._timer.store_corrupt),
            "dropped_rows": int(self._timer.dropped_rows),
            "quarantined": self._timer.quarantined_name,
        }

    def today(self) -> dict[str, Any]:
        now = time.time()
        start, _ = _today_bounds(now)
        return self._timer.summary(start=start, end=now)

    def week(self) -> Any:
        """Weekly review over the three ledgers (same composer as chat)."""
        from ..commitments.ledger import CommitmentLedger
        from ..decisions.journal import DecisionJournal
        from ..reviews.review import build_weekly_review

        home = self.home
        ledger = CommitmentLedger(
            str(home / "data" / "commitments.json")) if home else None
        journal = DecisionJournal(
            str(home / "data" / "decisions.json")) if home else None
        return build_weekly_review(commitments=ledger, decisions=journal,
                                   focus=self._timer)

    def month(self) -> Any:
        """Monthly review: the last 4 weekly reviews, never fabricated."""
        from ..commitments.ledger import CommitmentLedger
        from ..decisions.journal import DecisionJournal
        from ..reviews.review import (
            build_monthly_review,
            build_weekly_review,
        )

        home = self.home
        ledger = CommitmentLedger(
            str(home / "data" / "commitments.json")) if home else None
        journal = DecisionJournal(
            str(home / "data" / "decisions.json")) if home else None
        now = time.time()
        weeks = []
        for back in range(4):
            weeks.append(build_weekly_review(
                commitments=ledger, decisions=journal, focus=self._timer,
                now=now - back * 7 * 86400.0))
        return build_monthly_review(weeks=weeks, now=now)


def handle_focus_command(tail: str, svc: FocusService) -> str:
    """Designed ``/focus`` session handler (mix verbs live in chat).

    Verbs: start / pause / resume / stop / interrupt / status /
    today / week / month. ``/focus mix …`` is handled by the runtime
    (it needs the chat player) and never reaches this function.
    Never raises (usage on error).

    Wave 222: every verb delegates to ``focus_query`` (the one
    composed query brain/CLI/endpoint share); this handler only
    parses plain words and keeps the legacy designed frames.  Extra
    words after a verb that takes none refuse with usage instead of
    being silently ignored.
    """
    from .query import focus_query

    parts = (tail or "").strip().split(None, 1)
    verb = parts[0].lower() if parts else "status"
    rest = parts[1].strip() if len(parts) > 1 else ""
    usage = [
        "/focus start [label] [--mix <id>] · pause · resume · stop [note]",
        "/focus interrupt [note] · status · today · week · month",
        "/focus mix [list|show|play|assemble|refresh]",
    ]
    if verb in ("help", "actions", "sessions", "session", "home"):
        # Catalogue reads ride the same query, framed as help.
        action = "actions" if verb == "help" else verb
        out = focus_query(action, service=svc,
                          session_id=rest or None,
                          limit=100000)
        if verb == "help":
            return render_frame("Help", usage, commands=usage)
        return str(out.get("reply") or "")
    if verb not in ("start", "pause", "resume", "stop",
                    "interrupt", "status", "today", "week",
                    "month", ""):
        return render_frame("Usage", usage, commands=usage)
    if verb == "":
        verb = "status"
    if rest and verb in ("pause", "resume", "status", "today",
                         "week", "month"):
        return render_frame(
            "Usage",
            [f"/focus {verb} takes no extra words."] + usage,
            commands=usage)
    fields: dict[str, Any] = {}
    if verb == "start":
        fields["label"] = rest
    elif verb in ("stop", "interrupt"):
        fields["note"] = rest
    cap = _env_cap("NM_FOCUS_MAX_LIST")
    out = focus_query(verb, service=svc,
                      limit=cap if cap else 100000, **fields)
    reply = str(out.get("reply") or "")
    if not out.get("ok"):
        return reply
    if verb == "start":
        return render_frame(
            "Started",
            [reply,
             "pauses are subtracted; interruptions are logged, "
             "never punished."],
            commands=["/focus pause", "/focus stop",
                      "/focus interrupt <note>"])
    if verb == "pause":
        return render_frame("Paused", reply.splitlines(),
                            commands=["/focus resume", "/focus stop"])
    if verb == "resume":
        return render_frame("Resumed", [reply],
                            commands=["/focus pause", "/focus stop"])
    if verb == "stop":
        return render_frame("Stopped", reply.splitlines(),
                            commands=["/focus today", "/focus start"])
    if verb == "interrupt":
        return render_frame(
            "Interruption logged",
            reply.splitlines() + [
                "the session keeps running — the interruption is "
                "just counted."],
            commands=["/focus pause", "/focus stop", "/focus today"])
    if verb == "today":
        lines = reply.splitlines()
        if out.get("has_more"):
            lines.append(
                f"… {out['total'] - out['count']} more labels — "
                "NM_FOCUS_MAX_LIST is set; unset it (0) for all.")
        return render_frame("Today", lines,
                            commands=["/focus week", "/focus status"])
    if verb in ("week", "month"):
        return reply
    active = out.get("active")
    commands = (["/focus start [label]", "/focus today"]
                if active is None else
                ["/focus pause", "/focus stop",
                 "/focus interrupt <note>"])
    return render_frame("Status", reply.splitlines(),
                        commands=commands)
