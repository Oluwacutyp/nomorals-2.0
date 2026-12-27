"""God-tier interactive console: fullscreen, event-isolated, live.

Architecture:
- Alternate screen buffer (like nano): takes over the terminal completely.
- Dedicated input line at the bottom that NEVER gets overwritten.
- Event feed in a separate pane: incoming messages render there, not on your input.
- Background event queue: events are buffered and rendered on the next frame,
  never mid-keystroke.
- Auto-scales to terminal width: every line is width-truncated.
- Cyber-stealth palette: cyan #00F0FF, amber #FFB000, icy #A3B8CC.

Layout:
    ┌─ header ─────────────────────────────────────────────┐
    │ DEVON · live                    ⏱ uptime  📨 msgs  🧠 brain │
    ├─ main ───────────────────────────────────────────────┤
    │                                                      │
    │  dashboard / view content                            │
    │                                                      │
    ├─ events ─────────────────────────────────────────────┤
    │  › [12:34] telegram: new message from ...            │
    │  › [12:35] scheduler: job completed                  │
    ├─ input ──────────────────────────────────────────────┤
    │  ❯ _                                                │
    └─ status ─────────────────────────────────────────────┘
      [1]status [2]games [3]jobs [4]brain [d]debug [q]quit
"""

from __future__ import annotations

import io
import os
import sys
import threading
import time
from collections import deque
from typing import Any, Callable

from .failures import record_failure

# Unix-only stdlib modules. ``termios`` / ``tty`` do NOT exist on Windows
# (``ModuleNotFoundError: No module named 'termios'``) and ``select`` only
# works on sockets there. Import them guarded so this module IMPORTS
# cleanly on Windows — the chat bot imports the console package but never
# opens the fullscreen UI. All *uses* below check for None / fall back
# (msvcrt on Windows, sleep-and-return-None as last resort) instead of
# crashing. Never import these unguarded again.
try:
    import select
except ImportError:  # pragma: no cover - non-Unix
    select = None  # type: ignore[assignment]
try:
    import termios
except ImportError:  # pragma: no cover - Windows has no termios
    termios = None  # type: ignore[assignment]
try:
    import tty
except ImportError:  # pragma: no cover - Windows has no tty
    tty = None  # type: ignore[assignment]
try:
    import msvcrt
except ImportError:  # pragma: no cover - non-Windows
    msvcrt = None  # type: ignore[assignment]

from .palette import (
    BOLD,
    DIM,
    STEALTH_AMBER,
    STEALTH_CYAN,
    STEALTH_TEXT,
    paint,
    supports_color,
    truncate_visible,
    visible_width,
)
from .widgets import _ALT_SCREEN_OFF, _ALT_SCREEN_ON, _HIDE_CURSOR, _SHOW_CURSOR, _ScreenGuard

# Cyber-stealth palette (Gemini spec): truecolor, stdlib ANSI only.
# These aliases ARE the stealth codes — the old YELLOW/BRIGHT_CYAN
# aliases claimed the palette without ever emitting it.
AMBER = STEALTH_AMBER
ICY = STEALTH_TEXT
STEALTH = STEALTH_CYAN


# ── ninja ASCII art ──

NINJA_MARK = "﹝◉﹞"



class InputLine:
    """A real input line (prompt_toolkit idioms, stdlib-only).

    - command history: Up/Down arrows (in-memory; optional file persistence)
    - Tab completion via ``completer`` with a candidate popup
    - emacs bindings: Ctrl-A/E home/end, Ctrl-K kill-to-end, Ctrl-U kill
      line, Ctrl-W delete word, Ctrl-C clears the line (never exits)
    - Left/Right/Home/End/Delete keys, bracketed-paste support
    - syntax highlight via ``highlighter`` (paints the raw buffer)

    Feed it decoded keys: single chars, or escape sequences like
    ``"\\x1b[A"`` (Up). Bracketed paste arrives as one token:
    ``"\\x1b[200~<text>\\x1b[201~"``.
    Returns ``"submit"`` on Enter, ``"cancel"`` on Esc, ``"complete"``
    when Tab opened the popup, else None.
    """

    def __init__(
        self,
        *,
        completer: Callable[[str], list[str]] | None = None,
        highlighter: Callable[[str], str] | None = None,
        history_path: str | None = None,
        history_size: int = 200,
    ) -> None:
        self.completer = completer
        self.highlighter = highlighter
        self.buf = ""
        self.cursor = 0
        self.history: list[str] = []
        self._hist_idx = -1  # -1 = not browsing
        self._history_size = max(10, history_size)
        self._history_path = history_path
        self.popup: list[str] = []
        self._pending_submit = ""
        if history_path:
            self.load_history(history_path)

    # ── history ──

    def load_history(self, path: str) -> None:
        try:
            with open(path, encoding="utf-8") as fh:
                self.history = [ln.rstrip("\n") for ln in fh][-self._history_size:]
        except Exception as e:  # history is best-effort
            record_failure('godconsole.InputLine.load_history', e)

    def save_history(self, path: str | None = None) -> None:
        target = path or self._history_path
        if not target:
            return
        try:
            with open(target, "w", encoding="utf-8") as fh:
                fh.write("\n".join(self.history[-self._history_size:]))
        except Exception as e:  # history is best-effort
            record_failure('godconsole.InputLine.save_history', e)

    def _push_history(self, line: str) -> None:
        line = line.strip()
        if not line:
            return
        if self.history and self.history[-1] == line:
            return
        self.history.append(line)
        del self.history[: -self._history_size]

    def _hist_prev(self) -> None:
        if not self.history:
            return
        if self._hist_idx == -1:
            self._hist_idx = len(self.history) - 1
        elif self._hist_idx > 0:
            self._hist_idx -= 1
        self.buf = self.history[self._hist_idx]
        self.cursor = len(self.buf)

    def _hist_next(self) -> None:
        if self._hist_idx == -1:
            return
        if self._hist_idx < len(self.history) - 1:
            self._hist_idx += 1
            self.buf = self.history[self._hist_idx]
        else:
            self._hist_idx = -1
            self.buf = ""
        self.cursor = len(self.buf)

    # ── editing primitives ──

    def _insert(self, text: str) -> None:
        # Multiline paste: collapse to one line (input is single-line).
        text = " ".join(text.split("\n"))
        self.buf = self.buf[: self.cursor] + text + self.buf[self.cursor:]
        self.cursor += len(text)
        self._hist_idx = -1
        self.popup = []

    def _delete_word_before(self) -> None:
        end = self.cursor
        start = end
        while start > 0 and self.buf[start - 1] == " ":
            start -= 1
        while start > 0 and self.buf[start - 1] != " ":
            start -= 1
        self.buf = self.buf[:start] + self.buf[end:]
        self.cursor = start

    # ── key handling ──

    def key(self, key: str) -> str | None:
        """Feed one decoded key. Returns submit/cancel/complete or None."""
        # Bracketed paste: one token.
        if key.startswith("\x1b[200~"):
            inner = key[len("\x1b[200~"):]
            if inner.endswith("\x1b[201~"):
                inner = inner[: -len("\x1b[201~")]
            self._insert(inner)
            return None
        if key in ("\r", "\n"):
            line = self.buf
            self._push_history(line)
            self.buf = ""
            self.cursor = 0
            self._hist_idx = -1
            self.popup = []
            self._pending_submit = line
            return "submit"
        if key == "\x1b":  # bare Esc cancels the line
            self.buf = ""
            self.cursor = 0
            self.popup = []
            return "cancel"
        if key == "\t":
            return self._complete()
        # Arrows / Home / End / Delete.
        if key in ("\x1b[A", "\x1bOA"):
            self._hist_prev()
            return None
        if key in ("\x1b[B", "\x1bOB"):
            self._hist_next()
            return None
        if key in ("\x1b[C", "\x1bOC"):
            self.cursor = min(len(self.buf), self.cursor + 1)
            return None
        if key in ("\x1b[D", "\x1bOD"):
            self.cursor = max(0, self.cursor - 1)
            return None
        if key in ("\x1b[H", "\x1b[1~", "\x1bOH"):
            self.cursor = 0
            return None
        if key in ("\x1b[F", "\x1b[4~", "\x1bOF"):
            self.cursor = len(self.buf)
            return None
        if key in ("\x1b[3~",):  # Delete
            if self.cursor < len(self.buf):
                self.buf = self.buf[: self.cursor] + self.buf[self.cursor + 1:]
            return None
        # Emacs bindings.
        if key == "\x01":  # Ctrl-A
            self.cursor = 0
            return None
        if key == "\x05":  # Ctrl-E
            self.cursor = len(self.buf)
            return None
        if key == "\x0b":  # Ctrl-K kill to end
            self.buf = self.buf[: self.cursor]
            return None
        if key == "\x15":  # Ctrl-U kill whole line
            self.buf = ""
            self.cursor = 0
            return None
        if key == "\x17":  # Ctrl-W delete word
            self._delete_word_before()
            return None
        if key == "\x03":  # Ctrl-C clears the line, never exits
            self.buf = ""
            self.cursor = 0
            self.popup = []
            return None
        if key in ("\x7f", "\x08"):  # Backspace
            if self.cursor > 0:
                self.buf = self.buf[: self.cursor - 1] + self.buf[self.cursor:]
                self.cursor -= 1
                self.popup = []
            return None
        if len(key) == 1 and key.isprintable():
            self._insert(key)
            return None
        return None

    def _complete(self) -> str | None:
        """Tab completion: popup candidates, Tab cycles, Enter picks."""
        if not self.completer:
            return None
        # Complete the word under/at the cursor.
        head = self.buf[: self.cursor]
        m = len(head)
        while m > 0 and not head[m - 1].isspace():
            m -= 1
        prefix = head[m:]
        cands = [c for c in (self.completer(prefix) or []) if c.startswith(prefix)]
        if not cands:
            return None
        if len(cands) == 1:
            tail = self.buf[self.cursor:]
            self.buf = head[:m] + cands[0] + tail
            self.cursor = m + len(cands[0])
            return None
        # Multiple: popup; Tab cycles through them.
        if not self.popup or self.popup[0] != prefix:
            self.popup = [prefix] + cands
        else:
            self.popup.append(self.popup.pop(1))
        pick = self.popup[1]
        tail = self.buf[self.cursor:]
        self.buf = head[:m] + pick + tail
        self.cursor = m + len(pick)
        return "complete"

    # ── rendering ──

    def take_submit(self) -> str:
        """The line submitted by the last Enter (cleared on read)."""
        line, self._pending_submit = self._pending_submit, ""
        return line

    def render(self, prompt: str = "❯ ", *, color: bool | None = None,
               width: int = 80) -> list[str]:
        """Input row + optional completion popup row."""
        from .palette import truncate_visible

        body = self.highlighter(self.buf) if self.highlighter else self.buf
        # Cursor: split body at the cursor and draw a block.
        before = body[: self.cursor]
        after = body[self.cursor:]
        line = prompt + before + paint("█", STEALTH_CYAN, color=color) + after
        rows = [truncate_visible(line, width)]
        if len(self.popup) > 1:
            cands = "  ".join(self.popup[1:6])
            more = f" (+{len(self.popup) - 6})" if len(self.popup) > 6 else ""
            rows.append(
                truncate_visible(
                    paint("  ↳ ", DIM, color=color)
                    + paint(cands + more, STEALTH_CYAN, color=color),
                    width,
                )
            )
        return rows


def _learn_command(success: bool, elapsed_s: float) -> None:
    """Department learning per console command, fail-open.

    Command text is never recorded — only the outcome + latency.
    """
    try:
        from ..core.department_learning import record_outcome

        record_outcome("console", "godconsole_command", success,
                       latency_ms=elapsed_s * 1000)
    except Exception:  # noqa: BLE001 — learning is fail-open
        pass


class EventBuffer:
    """Bounded priority event buffer.  Background threads push, UI drains.

    The old posture was an unbounded ``queue``: a flooding
    background producer grew memory without limit and owner events
    queued behind thousands of background ones.  Now pending is
    bounded (backpressure by drop-oldest for background events,
    counted honestly), owner events are never dropped and drain
    first, and retained display history stays capped.
    """

    def __init__(self, max_events: int = 100, *,
                 max_pending: int | None = None):
        self._max = max(1, int(max_events))
        # Owner override: NM_CONSOLE_EVENT_PENDING=0 means unbounded.
        if max_pending is None:
            raw = (os.environ.get("NM_CONSOLE_EVENT_PENDING")
                   or "").strip()
            try:
                max_pending = int(raw) if raw else max(1000, self._max * 10)
            except ValueError:
                max_pending = max(1000, self._max * 10)
        self._max_pending = int(max_pending)
        self._pending: deque[str] = deque()
        self._owner_pending: deque[str] = deque()
        self._events: list[tuple[str, bool]] = []  # (text, owner)
        self._lock = threading.Lock()
        self._pushed = 0
        self._dropped = 0
        self._owner_pushed = 0

    def push(self, event: str, *, owner: bool = False) -> None:
        """Called from any thread. Never blocks the UI or producer."""
        with self._lock:
            self._pushed += 1
            if owner:
                self._owner_pushed += 1
                self._owner_pending.append(event)
                return
            if self._max_pending > 0:
                while len(self._pending) >= self._max_pending:
                    self._pending.popleft()  # drop oldest background
                    self._dropped += 1
            self._pending.append(event)

    def drain(self) -> list[str]:
        """Called from UI thread. Owner events first, then background."""
        return [text for text, _owner in self.drain_tagged()]

    def drain_tagged(self) -> list[tuple[str, bool]]:
        """Like drain(), keeping the owner flag per retained event.

        The muted-logs pane needs it: background events stay muted
        by default, owner events break the mute.
        """
        with self._lock:
            owner_new = [(e, True) for e in self._owner_pending]
            bg_new = [(e, False) for e in self._pending]
            self._owner_pending.clear()
            self._pending.clear()
            if bg_new or owner_new:
                # Background history trims to the cap first; owner
                # events append after and are never evicted by a
                # background flood.  Retained history is still
                # bounded overall (wave 11B: owner events used to
                # extend it forever — an unbounded leak in a
                # long-lived console).  The bound keeps the newest
                # owner events; pending owner events are never
                # dropped, only old displayed history ages out.
                retained_cap = max(self._max, len(owner_new))
                merged = (self._events + bg_new)[-self._max:]
                merged.extend(owner_new)
                self._events = merged[-retained_cap:]
            return list(self._events[-20:])  # last 20 for display

    def stats(self) -> dict[str, Any]:
        """Buffer posture: pushed/dropped/pending/retained (audit)."""
        with self._lock:
            return {"pushed": self._pushed, "dropped": self._dropped,
                    "owner_pushed": self._owner_pushed,
                    "pending": len(self._pending)
                    + len(self._owner_pending),
                    "retained": len(self._events),
                    "max_events": self._max,
                    "max_pending": self._max_pending}


class GodConsole:
    """Fullscreen interactive console with event isolation."""

    HEADER_H = 3
    EVENT_H = 6
    INPUT_H = 2
    STATUS_H = 3  # separator + two hint rows (every key named, none truncated)

    def __init__(
        self,
        *,
        snapshot: Callable[[], dict[str, Any]] | None = None,
        on_command: Callable[[str], str] | None = None,
        event_buffer: EventBuffer | None = None,
        completer: Callable[[str], list[str]] | None = None,
        highlighter: Callable[[str], str] | None = None,
        history_path: str | None = None,
        command_grace_s: float | None = None,
        command_workers: int | None = None,
    ):
        self._snapshot = snapshot or (lambda: {})
        self._on_command = on_command or (lambda cmd: "no command handler wired — type 'help' in a wired console")
        self._events = event_buffer or EventBuffer()
        self._input = InputLine(
            completer=completer,
            highlighter=highlighter,
            history_path=history_path,
        )
        self._view = "status"
        self._running = False
        self._width = 80
        self._height = 24
        self._output_lines: list[str] = []
        self._show_output = False  # command output takes the main pane
        self._logs_muted = True  # Grok spec: logs muted by default ([l] toggles)
        self._color = supports_color()
        # Command lanes: a typed command NEVER runs synchronously on
        # the UI thread behind the slowest command (the serial
        # queue).  Commands dispatch to reserved owner-interactive
        # PriorityLaneExecutor lanes; instant commands land within
        # a bounded grace, slow ones finish in background and their
        # output lands in the pane on a later frame.  Owner
        # overrides: NM_CONSOLE_COMMAND_GRACE_MS (0 = never block,
        # huge = synchronous), NM_CONSOLE_WORKERS (0 = unlimited).
        if command_grace_s is None:
            raw = (os.environ.get("NM_CONSOLE_COMMAND_GRACE_MS")
                   or "").strip()
            try:
                command_grace_s = float(raw) / 1000.0 if raw else 0.05
            except ValueError:
                command_grace_s = 0.05
        self._command_grace_s = max(0.0, float(command_grace_s))
        self._command_workers = command_workers
        self._lanes: Any = None
        self._lanes_lock = threading.Lock()
        self._pending_commands: list[tuple[int, str, Any]] = []
        self._command_seq = 0
        self._commands_completed = 0
        self._commands_failed = 0
        self._commands_cancelled = 0
        # Backpressure: pending command list is bounded (owner
        # override NM_CONSOLE_MAX_PENDING, 0 = unlimited); a flood
        # of submissions sheds the OLDEST still-queued command
        # (cancelled, counted) instead of growing without limit.
        raw_pending = (os.environ.get("NM_CONSOLE_MAX_PENDING")
                       or "").strip()
        try:
            self._max_pending = int(raw_pending) if raw_pending else 256
        except ValueError:
            self._max_pending = 256
        self._idle_event = threading.Event()
        self._idle_event.set()

    # -- command lanes --------------------------------------------------

    def _command_lanes(self):
        """Lazily built owner-interactive lanes (profile-aware width)."""
        with self._lanes_lock:
            if self._lanes is None:
                from ..core.lanes import PriorityLaneExecutor

                workers = self._command_workers
                if workers is None:
                    raw = (os.environ.get("NM_CONSOLE_WORKERS")
                           or "").strip()
                    if raw:
                        try:
                            workers = int(raw)
                        except ValueError:
                            workers = None
                if workers is not None and workers <= 0:
                    workers = max(8, (os.cpu_count() or 4) * 4)
                self._lanes = PriorityLaneExecutor(
                    workers=workers,
                    thread_name_prefix="console-command", work_kind="unknown")
            return self._lanes

    def submit_command(self, cmd: str) -> int:
        """Dispatch one command to the owner lane; returns its seq.

        The UI thread waits at most the grace window; output is
        appended by :meth:`_poll_command_results` when ready.
        Each command is its own key: a slow command never blocks
        a fast one submitted after it.
        """
        from ..core.lanes import INTERACTIVE

        self._command_seq += 1
        seq = self._command_seq
        started = time.perf_counter()

        def run() -> tuple[bool, str]:
            try:
                result = str(self._on_command(cmd))
            except Exception as exc:  # noqa: BLE001 — pane, not crash
                _learn_command(False, time.perf_counter() - started)
                return False, f"error: {exc}"
            _learn_command(True, time.perf_counter() - started)
            return True, result

        future = self._command_lanes().submit(
            run, priority=INTERACTIVE, key=f"console:{seq}")
        if self._max_pending > 0:
            while len(self._pending_commands) >= self._max_pending:
                old_seq, _old_cmd, old_future = \
                    self._pending_commands.pop(0)
                if old_future.cancel():
                    self._commands_cancelled += 1
                else:
                    # Already running: it will land via its lane;
                    # keep accounting honest by re-queueing it.
                    self._pending_commands.insert(
                        0, (old_seq, _old_cmd, old_future))
                    break
        self._pending_commands.append((seq, cmd, future))
        self._idle_event.clear()
        future.add_done_callback(lambda _f: self._poll_command_results())
        self._show_output = True
        if self._command_grace_s > 0:
            try:
                future.result(timeout=self._command_grace_s)
            except Exception:  # noqa: BLE001 — still running: fine
                pass
            self._poll_command_results()
        return seq

    def _poll_command_results(self) -> None:
        """Append finished command output to the pane.

        Safe from lane callbacks and the UI thread: a lock makes
        each finished command land exactly once, failed commands
        count as FAILED (the old code counted an error string as
        completed), and the idle event wakes ``wait_idle`` without
        polling.
        """
        with self._lanes_lock:
            still: list[tuple[int, str, Any]] = []
            for seq, cmd, future in self._pending_commands:
                if not future.done():
                    still.append((seq, cmd, future))
                    continue
                if future.cancelled():
                    self._commands_cancelled += 1
                    continue
                try:
                    ok, result = future.result()
                except Exception as exc:  # noqa: BLE001
                    ok, result = False, f"error: {exc}"
                if ok:
                    self._commands_completed += 1
                else:
                    self._commands_failed += 1
                self._output_lines.append(f"❯ {cmd}")
                self._output_lines.extend(str(result).split("\n")[:50])
                self._output_lines = self._output_lines[-200:]
                self._show_output = True
            self._pending_commands = still
            if not still:
                self._idle_event.set()

    def wait_idle(self, timeout: float = 5.0) -> bool:
        """Wait for pending commands (tests/shutdown); True if idle.

        Event-driven (lane completion callbacks set the idle
        event) — no polling sleep on any thread.
        """
        self._poll_command_results()
        if not self._pending_commands:
            return True
        return self._idle_event.wait(timeout=max(0.0, timeout)) \
            and not self._pending_commands

    def cancel_pending(self) -> int:
        """Cancel still-queued commands; returns how many cancelled.

        Running commands finish and land normally (a lane job is
        never killed mid-flight); queued ones shed immediately.
        """
        cancelled = 0
        with self._lanes_lock:
            pending = list(self._pending_commands)
        for _seq, _cmd, future in pending:
            if future.cancel():
                cancelled += 1
        self._poll_command_results()
        return cancelled

    def command_stats(self) -> dict[str, Any]:
        """Command-lane posture for health/audit."""
        stats: dict[str, Any] = {
            "submitted": self._command_seq,
            "completed": self._commands_completed,
            "failed": self._commands_failed,
            "cancelled": self._commands_cancelled,
            "pending": len(self._pending_commands),
            "max_pending": self._max_pending,
            "grace_s": self._command_grace_s,
        }
        if self._lanes is not None:
            stats["lanes"] = self._lanes.stats()
        return stats

    def close(self) -> None:
        """Shut the command lanes down (idempotent)."""
        with self._lanes_lock:
            lanes, self._lanes = self._lanes, None
        if lanes is not None:
            lanes.shutdown(wait=False)

    def push_event(self, event: str, *, owner: bool = False) -> None:
        """External API: push an event. Thread-safe, never blocks."""
        self._events.push(event, owner=owner)

    def _get_size(self) -> tuple[int, int]:
        try:
            size = os.get_terminal_size()
            return size.columns, size.lines
        except Exception as e:
            record_failure('godconsole.GodConsole._get_size', e)
            return 80, 24

    def _truncate(self, s: str, width: int) -> str:
        """Truncate to ``width`` display cells, ANSI/wide-char safe.

        Delegates to the palette specialist (the old hand-rolled
        version miscounted escape bytes and could slice mid-code).
        """
        return truncate_visible(s, width)

    def _render_header(self, w: int, snap: dict[str, Any] | None = None) -> list[str]:
        """The ONE status block: mark, uptime, msgs, brain. Stealth."""
        snap = snap if isinstance(snap, dict) else {}
        c = self.color if hasattr(self, "color") else self._color
        uptime = snap.get("uptime_s", 0) or 0
        mins = int(uptime // 60)
        brain = (snap.get("llm") or {}).get("active", "—")
        msgs = (snap.get("traffic") or {}).get("messages", 0)
        left = (f"  {paint(NINJA_MARK, STEALTH_CYAN, color=c)} "
                f"{paint('DEVON', STEALTH_CYAN + BOLD, color=c)} "
                f"{paint('· live', DIM, color=c)}")
        right = paint(f"⏱ {mins}m  📨 {msgs}  🧠 {brain}  ",
                      STEALTH_TEXT, color=c)
        pad = max(1, w - visible_width(left) - visible_width(right))
        return [
            truncate_visible(left + " " * pad + right, w),
            truncate_visible(
                paint("  universal agent os · no-morals 2.0",
                      STEALTH_TEXT, color=c), w),
            paint("─" * w, STEALTH_CYAN, color=c),
        ]

    def _render_main(self, w: int, h: int,
                     snap: dict[str, Any] | None = None) -> list[str]:
        from .dashboard import render_view

        if self._show_output and self._output_lines:
            tail = self._output_lines[-h:]
            result = [truncate_visible(ln, w) for ln in tail]
        else:
            if snap is None:
                try:
                    snap = self._snapshot() or {}
                except Exception as e:
                    record_failure('godconsole.GodConsole._render_main#snap', e)
                    snap = {}
            try:
                content = render_view(snap, self._view, bare=True,
                                      color=self._color)
            except Exception as e:
                record_failure('godconsole.GodConsole._render_main', e)
                content = "view unavailable"
            result = [truncate_visible(ln, w)
                      for ln in content.split("\n")[:h]]
        while len(result) < h:
            result.append("")
        return result

    def _render_events(self, w: int) -> list[str]:
        """Fixed event region. Logs muted by default (Grok spec):
        background events collapse to one muted count line, owner
        events always show, [l] unmutes the full feed."""
        c = self._color
        tagged = self._events.drain_tagged()
        lines = [paint("─" * w, STEALTH_CYAN, color=c)]
        ts = time.strftime("%H:%M")
        if self._logs_muted:
            owner = [t for t, is_owner in tagged if is_owner]
            muted = len(tagged) - len(owner)
            for evt in owner[-3:]:
                lines.append(truncate_visible(
                    f"  {paint('›', STEALTH_AMBER, color=c)} "
                    f"{paint(ts, DIM, color=c)} "
                    f"{paint(evt, STEALTH_TEXT, color=c)}", w))
            lines.append(truncate_visible(
                paint(f"  logs muted · {muted} background event(s) · "
                      "[l] show", DIM, color=c), w))
        else:
            for evt, is_owner in tagged[-5:]:
                mark = STEALTH_AMBER if is_owner else STEALTH_CYAN
                lines.append(truncate_visible(
                    f"  {paint('›', mark, color=c)} "
                    f"{paint(ts, DIM, color=c)} "
                    f"{paint(evt, STEALTH_TEXT, color=c)}", w))
            if not tagged:
                lines.append(paint("  (quiet — [l] mute)", DIM, color=c))
        while len(lines) < self.EVENT_H:
            lines.append("")
        return lines[:self.EVENT_H]

    def _render_input(self, w: int) -> list[str]:
        rows = [paint("─" * w, STEALTH_CYAN, color=self._color)]
        rows.extend(
            self._input.render(paint("  ❯ ", STEALTH_CYAN, color=self._color),
                               color=self._color, width=w)
        )
        return rows

    def _input_height(self, w: int) -> int:
        # Separator row + input row (+ completion popup row when open).
        return 1 + len(self._input.render("", color=False, width=w))

    def _render_status(self, w: int) -> list[str]:
        c = self._color
        keys = [("1", "status"), ("2", "games"), ("3", "jobs"),
                ("4", "brain"), ("5", "adapters"), ("6", "health"),
                ("d", "debug"), ("l", "logs"), ("q", "quit")]
        def row(pairs):
            return truncate_visible("  " + " ".join(
                f"{paint(f'[{k}]', STEALTH_CYAN, color=c)}"
                f"{paint(label, STEALTH_TEXT, color=c)}"
                for k, label in pairs), w)
        second = row(keys[5:])
        if w >= 70:
            second = truncate_visible(
                second + paint("  ↑↓ history · tab complete", DIM, color=c), w)
        return [paint("─" * w, STEALTH_CYAN, color=c),
                row(keys[:5]), second]

    def _render_frame(self) -> str:
        self._poll_command_results()
        w, h = self._width, self._height
        input_h = self._input_height(w)
        main_h = h - self.HEADER_H - self.EVENT_H - input_h - self.STATUS_H
        main_h = max(5, main_h)

        try:
            snap = self._snapshot() or {}
        except Exception as e:
            record_failure('godconsole.GodConsole._render_frame', e)
            snap = {}
        if not isinstance(snap, dict):
            snap = {}
        lines = []
        lines.extend(self._render_header(w, snap))
        lines.extend(self._render_main(w, main_h, snap))
        lines.extend(self._render_events(w))
        input_rows = self._render_input(w)
        lines.extend(input_rows)
        lines.extend(self._render_status(w))

        # Ensure exact height
        while len(lines) < h:
            lines.append("")
        lines = lines[:h]

        # Move cursor to top, render all lines
        out = "\x1b[H"  # cursor home
        for line in lines:
            out += line + "\x1b[K\n"  # clear to end of line
        # Position cursor at the input row, after the prompt + cursor offset.
        input_row = self.HEADER_H + main_h + self.EVENT_H + 1
        cursor_col = 4 + visible_width(self._input.buf[:self._input.cursor])
        out += f"\x1b[{input_row + 1};{cursor_col + 1}H"
        return out

    def _wait_key_windows(self, timeout: float) -> str | None:
        """Windows key wait via ``msvcrt``.

        ``select.select()`` cannot wait on stdin on Windows (it only works
        on sockets), so poll ``msvcrt.kbhit()`` instead. Arrow keys arrive
        as a ``\\x00``/``\\xe0`` prefix + code; map them to the ANSI
        sequences the POSIX path produces so ``InputLine`` sees one shape.
        """
        assert msvcrt is not None
        deadline = time.monotonic() + max(0.0, timeout)
        while time.monotonic() < deadline:
            try:
                if msvcrt.kbhit():
                    ch = msvcrt.getwch()
                    if ch in ("\x00", "\xe0"):
                        code = msvcrt.getwch()
                        mapping = {
                            "H": "\x1b[A",  # Up
                            "P": "\x1b[B",  # Down
                            "K": "\x1b[D",  # Left
                            "M": "\x1b[C",  # Right
                        }
                        return mapping.get(code)
                    if ch == "\r":
                        return "\n"
                    return ch
            except Exception as e:  # console input is best-effort
                record_failure('godconsole.GodConsole._wait_key_windows', e)
                return None
            time.sleep(0.02)
        return None

    def _wait_key(self, timeout: float) -> str | None:
        """Return a keypress if one arrives within ``timeout`` seconds, else None.

        ``None`` is a timer tick: the caller should re-render the frame and
        wait again, so background events (pushed via :meth:`push_event`) and
        snapshot changes appear live without any keypress.
        """
        if msvcrt is not None:
            return self._wait_key_windows(timeout)
        stdin = sys.stdin
        try:
            fd = stdin.fileno()
        except (OSError, io.UnsupportedOperation):
            fd = None
        target = [fd] if fd is not None else [stdin]
        try:
            r, _, _ = select.select(target, [], [], timeout)
        except Exception as e:  # select may fail on odd fds
            record_failure('godconsole.GodConsole._wait_key', e)
            time.sleep(max(0.0, timeout))
            return None
        if not r:
            return None
        ch = stdin.read(1)
        if ch == "\x1b":
            # Escape sequence (arrows, etc.): read the rest without blocking.
            extra = ""
            while len(extra) < 8:
                try:
                    r2, _, _ = select.select(target, [], [], 0.05)
                except Exception as e:
                    record_failure('godconsole.GodConsole._wait_key#2', e)
                    break
                if not r2:
                    break
                c = stdin.read(1)
                extra += c
                if c.isalpha() or c == "~":
                    break
            ch += extra
            if ch == "\x1b[200~":
                # Bracketed paste: swallow everything up to the end marker
                # and deliver it as one token.
                body = ""
                while True:
                    try:
                        r3, _, _ = select.select(target, [], [], 1.0)
                    except Exception as e:
                        record_failure('godconsole.GodConsole._wait_key#3', e)
                        break
                    if not r3:
                        break
                    body += stdin.read(1)
                    if body.endswith("\x1b[201~"):
                        break
                    if len(body) > 100_000:  # sanity cap
                        break
                ch += body
        return ch

    def _handle_key(self, key: str) -> bool:
        """Handle a keypress. Returns False to quit."""
        if key in ("q", "\x03") and not self._input.buf:
            # q / Ctrl-C on an empty line quits; Ctrl-C on a non-empty
            # line only clears it (InputLine handles that).
            return False
        if key == "\x1b":
            # Esc on empty input quits; on non-empty input cancels the line.
            if not self._input.buf:
                return False
        if key == "l" and not self._input.buf:
            self._logs_muted = not self._logs_muted
            return True
        if key in ("1", "2", "3", "4", "5", "6", "d") and not self._input.buf:
            # Bare view keys only when the input line is empty (typing
            # "1" as a command must not switch views).
            views = {"1": "status", "2": "games", "3": "jobs", "4": "brain",
                     "5": "adapters", "6": "health", "d": "debug"}
            self._view = views[key]
            self._show_output = False
            return True
        action = self._input.key(key)
        if action == "submit":
            cmd = self._input.take_submit().strip()
            if cmd:
                self.submit_command(cmd)
            return True
        if action == "cancel":
            self._show_output = False
            return True
        return True

    def run(self) -> str:
        """Main loop. Takes over the terminal until quit.

        The frame re-renders on every tick (~1s) even with no input, so the
        display stays live: uptime, event feed and view content all refresh
        without a keypress. Raw mode is set once for the session (not per
        keystroke).
        """
        if not self._color:
            return "god console needs a real terminal"

        TICK = 1.0
        guard = _ScreenGuard(isolate=True)
        fd = sys.stdin.fileno()
        try:
            with guard:
                tty_out = guard.tty
                # Alternate screen + hide cursor (we draw our own) +
                # bracketed paste (multi-line paste arrives as one token).
                tty_out.write(_ALT_SCREEN_ON + _HIDE_CURSOR + "\x1b[?2004h")
                tty_out.flush()

                # Raw mode once for the whole session. Skipped on
                # platforms without termios/tty (Windows): the console
                # still renders, it just cannot take over the terminal
                # in raw mode, so key handling falls back to the
                # msvcrt path in _wait_key.
                try:
                    if termios is None or tty is None:
                        raise RuntimeError("no termios/tty on this platform")
                    old_attrs = termios.tcgetattr(fd)
                    tty.setraw(fd)
                    raw = True
                except Exception as e:
                    record_failure('godconsole.GodConsole.run', e)
                    old_attrs = None
                    raw = False

                try:
                    self._running = True
                    self._width, self._height = self._get_size()

                    while self._running:
                        # Check for resize
                        w, h = self._get_size()
                        if (w, h) != (self._width, self._height):
                            self._width, self._height = w, h
                            # Full clear on resize
                            tty_out.write("\x1b[2J")

                        # Render frame on every iteration (tick or keypress)
                        tty_out.write(self._render_frame())
                        tty_out.flush()

                        # Wait for a key, but wake up on the tick so the
                        # display never goes stale waiting for input.
                        try:
                            key = self._wait_key(TICK)
                        except Exception as e:
                            record_failure('godconsole.GodConsole.run#2', e)
                            break

                        if key is None:
                            continue  # timer tick: re-render

                        if not self._handle_key(key):
                            break
                finally:
                    if raw and old_attrs is not None and termios is not None:
                        termios.tcsetattr(fd, termios.TCSADRAIN, old_attrs)

                # Restore: leave paste mode, alt screen, cursor.
                tty_out.write("\x1b[?2004l" + _ALT_SCREEN_OFF + _SHOW_CURSOR)
                tty_out.flush()
                self._input.save_history()
                return "console closed"

        except Exception as exc:
            return f"console error: {exc}"
        finally:
            self._running = False


__all__ = [
    'AMBER',
    'ICY',
    'NINJA_MARK',
    'InputLine',
    'EventBuffer',
    'GodConsole',
]
