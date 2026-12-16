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

    def pause(self) -> Any:
        return self._timer.pause()

    def resume(self) -> Any:
        return self._timer.resume()

    def stop(self, note: str = "") -> Any:
        return self._timer.stop(note=note)

    def interrupt(self, note: str = "") -> Any:
        """Log an interruption without stopping the session.

        Census #20: this existed on the timer with no verb anywhere.
        """
        return self._timer.interrupt(note=note)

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


def _today_lines(svc: FocusService) -> list[str]:
    summary = svc.today()
    cap = _env_cap("NM_FOCUS_MAX_LIST")
    rows, truncated = _capped(summary["by_label"], cap)
    lines = [f"today: {format_duration(summary['total_seconds'])} "
             f"across {summary['sessions']} session(s)"]
    for row in rows:
        lines.append(f"  {row['label']}: {format_duration(row['seconds'])} "
                     f"({row['sessions']}×, {row['interruptions']} "
                     "interruptions)")
    if truncated:
        lines.append(f"… {len(summary['by_label']) - len(rows)} more labels — "
                     "NM_FOCUS_MAX_LIST is set; unset it (0) for all.")
    return lines


def handle_focus_command(tail: str, svc: FocusService) -> str:
    """Designed ``/focus`` session handler (mix verbs live in chat).

    Verbs: start / pause / resume / stop / interrupt / status /
    today / week / month. ``/focus mix …`` is handled by the runtime
    (it needs the chat player) and never reaches this function.
    Never raises (usage on error).
    """
    parts = (tail or "").strip().split(None, 1)
    verb = parts[0].lower() if parts else "status"
    rest = parts[1] if len(parts) > 1 else ""
    usage = [
        "/focus start [label] [--mix <id>] · pause · resume · stop [note]",
        "/focus interrupt [note] · status · today · week · month",
        "/focus mix [list|show|play|assemble|refresh]",
    ]
    if verb == "start":
        label = rest.strip()
        try:
            s = svc.start(label=label)
        except ValueError as exc:
            return str(exc)
        label_txt = f" ({s.label})" if s.label else ""
        return render_frame(
            "Started",
            [f"focus started{label_txt}.",
             "pauses are subtracted; interruptions are logged, "
             "never punished."],
            commands=["/focus pause", "/focus stop",
                      "/focus interrupt <note>"])
    if verb == "pause":
        try:
            s = svc.pause()
        except (KeyError, ValueError) as exc:
            return str(exc)
        return render_frame(
            "Paused",
            [f"paused ({s.label or 'untitled'}).",
             f"{format_duration(s.elapsed())} focused so far."],
            commands=["/focus resume", "/focus stop"])
    if verb == "resume":
        try:
            s = svc.resume()
        except (KeyError, ValueError) as exc:
            return str(exc)
        return render_frame(
            "Resumed",
            [f"resumed ({s.label or 'untitled'})."],
            commands=["/focus pause", "/focus stop"])
    if verb == "stop":
        try:
            s = svc.stop(note=rest.strip())
        except (KeyError, ValueError) as exc:
            return str(exc)
        total = format_duration(s.elapsed())
        lines = [f"stopped ({s.label or 'untitled'}) — {total} focused."]
        if s.interruptions:
            lines.append(f"{s.interruptions} interruption(s) logged.")
        return render_frame("Stopped", lines,
                            commands=["/focus today", "/focus start"])
    if verb == "interrupt":
        try:
            s = svc.interrupt(note=rest.strip())
        except (KeyError, ValueError) as exc:
            return str(exc)
        return render_frame(
            "Interruption logged",
            [f"({s.label or 'untitled'}): {s.interruptions} "
             "interruption(s) this session.",
             "the session keeps running — the interruption is just "
             "counted."],
            commands=["/focus pause", "/focus stop", "/focus today"])
    if verb == "today":
        return render_frame("Today", _today_lines(svc),
                            commands=["/focus week", "/focus status"])
    if verb == "week":
        return svc.week().render_markdown()
    if verb == "month":
        return svc.month().render_markdown()
    if verb in ("status", ""):
        st = svc.status()
        lines = _today_lines(svc)
        active = st["active"]
        if active is None:
            lines = ["no focus session running."] + lines
            return render_frame("Status", lines,
                                commands=["/focus start [label]",
                                          "/focus today"])
        state = "paused" if st["state"] == "paused" else "running"
        label = f" ({active['label']})" if active.get("label") else ""
        lines = [f"focus {state}{label} — "
                 f"{format_duration(st['elapsed_seconds'])} so far."] + lines
        return render_frame("Status", lines,
                            commands=["/focus pause", "/focus stop",
                                      "/focus interrupt <note>"])
    if verb == "help":
        return render_frame("Help", usage, commands=usage)
    return render_frame("Usage", usage, commands=usage)
