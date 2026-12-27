"""The curses driver. Deliberately thin.

Every decision — what to show, where the cursor goes, what a key means — is made
in ``model.py``. This file reads keys, calls the model, and blits the result.
There is almost nothing here to get wrong, and what is here cannot be unit
tested, so keeping it small is the point.
"""

from __future__ import annotations

try:
    import curses
except ImportError:
    curses = None  # type: ignore[assignment]

CURSES_AVAILABLE = curses is not None


def _require_curses() -> None:
    if curses is None:
        raise RuntimeError(
            "TUI is unavailable: curses is not installed "
            "(on Windows: pip install windows-curses)")
import os
import threading
import time
from typing import Any, Callable

from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
from ..core.logging_setup import get_logger
from .keybindings import merge_bindings
from .model import KeyAction, Panel, TuiState, action_for, render
from .recovery import FrameBudget, SubmitWatchdog
from .themes import resolve_theme

__all__ = ["TuiApp", "run", "CURSES_AVAILABLE"]

_log = get_logger(__name__)

_KINDS = {
    "status": 1, "input": 2, "error": 3, "tool": 4, "assistant": 5,
    "user": 6, "help": 7, "code": 8, "md_head": 9, "md_quote": 10,
    "search": 11, "search_match": 12, "palette": 13, "palette_sel": 14,
}


class TuiApp:
    """Owns the curses window and the :class:`TuiState`."""

    def __init__(
        self,
        context: Any = None,
        *,
        state: TuiState | None = None,
        on_submit: Callable[[str], None] | None = None,
        bindings: dict[str, KeyAction] | None = None,
        history_path: str | None = None,
        theme: dict[str, Any] | None = None,
        theme_name: str = "default",
    ) -> None:
        self.context = context
        self.state = state or TuiState()
        self.on_submit = on_submit or (lambda text: None)
        # An explicitly empty owner map is respected exactly —
        # never silently replaced by the defaults.
        self.bindings = merge_bindings(bindings)
        self.theme = theme
        self.theme_name = theme_name
        self.watchdog = SubmitWatchdog()
        self.frame_budget = FrameBudget()
        if history_path:
            self.state.history_path = history_path
            self.state.load_history()
        self._screen: Any = None
        self._running = False
        # Submit lanes: every submit is tracked (sequence +
        # generation).  Owner keys never wait behind a submit —
        # they run on the input thread — and submits run in
        # parallel lanes (unlimited by default, owner-bounded via
        # NM_TUI_SUBMIT_WORKERS).  Busy is a refcount over the
        # current generation, so one finishing submit can never
        # clear another's busy flag, and Cancel actually retires
        # the generation: stale completions cannot touch status,
        # busy, or the scrollback error surface.
        self._submit_lock = threading.Lock()
        self._submit_seq = 0
        self._generation = 0
        self._inflight: dict[int, int] = {}  # seq -> generation
        self._pool: ThreadPoolExecutor | None = None
        self._last_frame: list[tuple[str, str]] = []
        self._last_size: tuple[int, int] = (0, 0)

    # ── key handling ─────────────────────────────────────────────────────────

    def handle(self, key: str) -> bool:
        """Apply one key. Returns False when the app should exit."""
        if self.state.palette is not None:
            return self._handle_palette(key)
        if self.state.search is not None:
            return self._handle_search(key)

        action = action_for(key, self.state, self.bindings)
        state = self.state

        if action is KeyAction.QUIT:
            return False
        if state.help_visible and action is not KeyAction.HELP:
            # Any key dismisses the help overlay; the key itself is swallowed
            # so a stray keypress cannot type into the buffer underneath.
            state.help_visible = False
            return True
        if action is KeyAction.HELP:
            state.toggle_help()
            return True
        if action is KeyAction.ESCAPE:
            return True
        if action is KeyAction.SUBMIT:
            text = state.submit()
            if text:
                return self._submit_text(text)
            return True
        if action is KeyAction.PALETTE:
            state.open_palette()
            return True
        if action is KeyAction.HIST_SEARCH:
            state.open_history_search()
            return True
        if action is KeyAction.SEARCH_OPEN:
            state.open_search()
            return True
        if action is KeyAction.TAB_COMPLETE:
            state.complete_tab()
            return True
        if action is KeyAction.CANCEL:
            self.cancel_submits()
            return True
        if action is KeyAction.CLEAR:
            state.clear()
            return True
        if action is KeyAction.FOCUS_NEXT:
            state.cycle_focus()
            return True
        if action is KeyAction.UNDO and state.focus is Panel.INPUT:
            state.undo()
            return True
        editing = {
            KeyAction.HISTORY_PREV: state.history_prev,
            KeyAction.HISTORY_NEXT: state.history_next,
            KeyAction.CURSOR_LEFT: lambda: state.move(-1),
            KeyAction.CURSOR_RIGHT: lambda: state.move(1),
            KeyAction.HOME: state.home,
            KeyAction.END: state.end,
            KeyAction.BACKSPACE: state.backspace,
            KeyAction.DELETE_CHAR: state.delete_char,
            KeyAction.KILL_TO_END: state.kill_to_end,
            KeyAction.KILL_TO_START: state.kill_to_start,
            KeyAction.KILL_WORD_BACK: state.kill_word_back,
            KeyAction.YANK: state.yank,
            KeyAction.TRANSPOSE: state.transpose,
            KeyAction.WORD_LEFT: state.word_left,
            KeyAction.WORD_RIGHT: state.word_right,
        }
        if action in editing:
            if state.focus is Panel.INPUT:
                editing[action]()
            return True
        if action is KeyAction.SCROLL_UP:
            state.scroll_by(1, viewport=self._viewport_height())
        elif action is KeyAction.SCROLL_DOWN:
            state.scroll_by(-1, viewport=self._viewport_height())
        elif action is KeyAction.PAGE_UP:
            state.scroll_by(self._viewport_height(), viewport=self._viewport_height())
        elif action is KeyAction.PAGE_DOWN:
            state.scroll_by(-self._viewport_height(), viewport=self._viewport_height())
        elif action is KeyAction.SCROLL_TOP:
            state.scroll_top(viewport=self._viewport_height())
        elif action is KeyAction.SCROLL_BOTTOM:
            state.scroll_bottom()
        elif len(key) == 1 and key.isprintable() and self.state.focus is Panel.INPUT:
            state.insert(key)
        elif len(key) > 1 and self.state.focus is Panel.INPUT \
                and not key.startswith("\x1b"):
            # Paste delivered as one string: one undo unit, never
            # a self-submitting sequence of lines.
            state.insert_paste(key)
        return True

    def _handle_palette(self, key: str) -> bool:
        """Keys while the command palette / history picker is open."""
        action = action_for(key, self.state, self.bindings)
        state = self.state
        if action is KeyAction.QUIT:
            return False
        if action in (KeyAction.ESCAPE, KeyAction.CANCEL, KeyAction.PALETTE):
            state.close_palette()
            return True
        if action is KeyAction.SUBMIT:
            return self._palette_choose()
        if action in (KeyAction.HISTORY_PREV, KeyAction.SCROLL_UP):
            state.palette_move(-1)
        elif action in (KeyAction.HISTORY_NEXT, KeyAction.SCROLL_DOWN):
            state.palette_move(1)
        elif action is KeyAction.BACKSPACE:
            state.palette_backspace()
        elif len(key) == 1 and key.isprintable():
            state.palette_type(key)
        return True

    def _palette_choose(self) -> bool:
        """Run the highlighted palette item."""
        item = self.state.palette_select()
        if item is None:
            return True
        if item.kind == "slash":
            return self._submit_text(item.payload)
        if item.kind == "insert":
            self.state.insert(item.payload)
            return True
        # internal command
        payload = item.payload
        if payload == "quit":
            return False
        if payload == "clear":
            self.state.clear()
        elif payload == "toggle-markdown":
            self.state.toggle_markdown()
            self.state.status = f"markdown {'on' if self.state.markdown else 'off'}"
        elif payload == "toggle-timestamps":
            self.state.toggle_timestamps()
            self.state.status = f"timestamps {'on' if self.state.show_timestamps else 'off'}"
        elif payload == "scroll-top":
            self.state.scroll_top(viewport=self._viewport_height())
        elif payload == "scroll-bottom":
            self.state.scroll_bottom()
        return True

    def _handle_search(self, key: str) -> bool:
        """Keys while incremental scrollback search is open (less-style)."""
        action = action_for(key, self.state, self.bindings)
        state = self.state
        if action is KeyAction.QUIT:
            return False
        if action in (KeyAction.ESCAPE, KeyAction.CANCEL, KeyAction.SEARCH_CLOSE):
            state.close_search()
            return True
        if action in (KeyAction.SUBMIT, KeyAction.SEARCH_OPEN,
                      KeyAction.SCROLL_DOWN, KeyAction.HISTORY_NEXT):
            state.search_step(1)
        elif action in (KeyAction.SCROLL_UP, KeyAction.HISTORY_PREV):
            state.search_step(-1)
        elif action is KeyAction.BACKSPACE:
            state.search_backspace()
        elif len(key) == 1 and key.isprintable():
            state.search_type(key)
        return True

    def cancel_submits(self) -> int:
        """Retire the current submit generation (owner cancel).

        In-flight handlers keep running (a thread cannot be killed
        safely) but their completions are stale: they cannot clear
        busy, overwrite status, or surface errors.  Returns how
        many submits were retired.  Recorded under the true label:
        owner-closed route = ``denied``, never failure/success.
        """
        with self._submit_lock:
            retired = sum(1 for gen in self._inflight.values()
                          if gen == self._generation)
            self._generation += 1
        self.state.set_idle()
        self.state.status = "cancelled"
        if retired:
            self._record("submit_cancelled", False,
                         detail=f"owner cancelled {retired} submit(s)",
                         status="denied")
        return retired

    def inflight(self) -> int:
        """Submits currently running in the current generation."""
        with self._submit_lock:
            return sum(1 for gen in self._inflight.values()
                       if gen == self._generation)

    def _record(self, action: str, success: bool, *, detail: str = "",
                latency_ms: float | None = None,
                status: str | None = None) -> None:
        """Department-learning wiring, fail-open: learning never
        breaks the terminal."""
        try:
            from .department import record_outcome

            record_outcome(action, success, detail=detail,
                           latency_ms=latency_ms, status=status)
        except Exception:  # noqa: BLE001 — fail-open by contract
            _log.debug("tui learning record unavailable", exc_info=True)

    def _submit_text(self, text: str) -> bool:
        """Echo a line, record it in history, and run the handler
        on a tracked submit lane."""
        state = self.state
        text = text.strip()
        if not text:
            return True
        state.record_history(text)
        if state.history_path:
            # Durable now, not only at clean exit: a crash must not
            # eat the session's history (atomic write in the model).
            if not state.save_history():
                self._record("history_save", False,
                             detail="errored: history save failed",
                             status="errored")
        state.say(f"{state.prompt}{text}", kind="user")
        state.set_busy()
        with self._submit_lock:
            self._submit_seq += 1
            seq, generation = self._submit_seq, self._generation
            self._inflight[seq] = generation
        self.watchdog.track(seq)
        try:
            if self._screen is None:
                # Embedded/test mode: run inline so the caller sees
                # the result before handle() returns.
                self._run_submit(text, seq, generation)
            else:
                # Live mode: parallel lane so the input loop (the
                # owner lane) keeps redrawing and accepting keys.
                self._dispatch(text, seq, generation)
        except Exception as exc:  # noqa: BLE001 — dispatch failure
            # Never leak inflight/busy: clean up and name it.
            with self._submit_lock:
                self._inflight.pop(seq, None)
                still_busy = any(
                    gen == self._generation
                    for gen in self._inflight.values())
            self.watchdog.release(seq)
            if not still_busy:
                state.set_idle()
            state.error(f"submit dispatch failed: "
                        f"{type(exc).__name__}: {exc}")
            self._record("submit_dispatch", False,
                         detail=f"errored: {type(exc).__name__}: "
                                f"{exc}", status="errored")
        return True

    def _dispatch(self, text: str, seq: int, generation: int) -> None:
        try:
            workers = int(os.environ.get("NM_TUI_SUBMIT_WORKERS", "0"))
        except ValueError:
            workers = 0
        if workers > 0:
            with self._submit_lock:
                if self._pool is None:
                    self._pool = ThreadPoolExecutor(
                        max_workers=workers,
                        thread_name_prefix="tui-submit", work_kind="unknown")
                pool = self._pool
            pool.submit(self._run_submit, text, seq, generation)
        else:
            # Owner default: unlimited lanes, one thread per submit,
            # tracked so busy/cancel stay truthful.
            threading.Thread(
                target=self._run_submit, args=(text, seq, generation),
                daemon=True, name=f"tui-submit-{seq}").start()

    def _run_submit(self, text: str, seq: int | None = None,
                    generation: int | None = None) -> None:
        """Run the submit handler, reporting failures without
        killing the UI; stale generations report to learning only."""
        started = time.perf_counter()
        if seq is None:  # direct call (tests / embedded drivers)
            with self._submit_lock:
                self._submit_seq += 1
                seq, generation = self._submit_seq, self._generation
                self._inflight[seq] = generation
        outcome, detail, status = True, "submit completed", None
        try:
            self.on_submit(text)
        except KeyboardInterrupt:  # noqa: E106 - /quit arrives as KeyboardInterrupt; stop the loop
            outcome, detail, status = False, "quit via handler", "denied"
            self.stop()
        except Exception as exc:  # noqa: BLE001 - one bad command must not kill the UI
            outcome = False
            detail = f"errored: {type(exc).__name__}: {exc}"
            status = "errored"
            with self._submit_lock:
                current = generation == self._generation
            if current:
                self.state.error(f"{type(exc).__name__}: {exc}")
        finally:
            with self._submit_lock:
                self._inflight.pop(seq, None)
                still_busy = any(gen == self._generation
                                 for gen in self._inflight.values())
                current = generation == self._generation
            if current and not still_busy:
                self.state.set_idle()
            self.watchdog.release(seq)
            self._record("submit", outcome, detail=detail,
                         latency_ms=(time.perf_counter() - started) * 1000,
                         status=status)

    def _viewport_height(self) -> int:
        if self._screen is None:
            return 20
        try:
            height, _width = self._screen.getmaxyx()
        except Exception:  # noqa: BLE001 — fall back to curses globals
            _require_curses()
            height = curses.LINES
        return max(3, height - 2)

    # ── drawing ──────────────────────────────────────────────────────────────

    def draw(self) -> None:
        _require_curses()
        if self._screen is None:
            return
        height, width = self._screen.getmaxyx()
        started = time.perf_counter()
        frame = render(self.state, width=width, height=height)
        self.frame_budget.record(
            (time.perf_counter() - started) * 1000)
        try:
            curses.curs_set(0 if self.state.help_visible else 1)
        except curses.error:  # noqa: E103 - some terminals reject cursor visibility changes
            pass
        rows = frame.rows[:height]
        full = (height, width) != self._last_size \
            or len(rows) != len(self._last_frame)
        if full:
            self._screen.erase()
        for index, (text, kind) in enumerate(rows):
            if not full and self._last_frame[index] == (text, kind):
                continue  # unchanged row: no repaint, no flicker
            attribute = curses.A_NORMAL
            if curses.has_colors():
                pair = _KINDS.get(kind, 0)
                # COLOR_PAIRS bounds pair indices (COLORS bounds
                # colour numbers) — never index past the terminal.
                if 0 < pair < max(1, curses.COLOR_PAIRS):
                    attribute = curses.color_pair(pair)
            if kind == "status":
                attribute |= curses.A_REVERSE
            if kind in ("help", "md_head", "search_match"):
                attribute |= curses.A_BOLD
            if kind in ("search", "palette_sel"):
                attribute |= curses.A_REVERSE
            try:
                # Pad to clear leftovers from a longer previous row.
                self._screen.addnstr(
                    index, 0, text.ljust(max(0, width - 1)),
                    width - 1, attribute)
            except curses.error:  # noqa: E103 - writing the bottom-right cell always raises; ignore it
                pass
        self._last_frame = list(rows)
        self._last_size = (height, width)
        try:
            self._screen.move(frame.cursor_row, frame.cursor_col)
        except curses.error:  # noqa: E103 - cursor off-screen; refresh still paints the frame
            pass
        self._screen.refresh()

    # ── loop ─────────────────────────────────────────────────────────────────

    def run(self, screen: Any) -> None:
        _require_curses()
        self._screen = screen
        self._running = True
        try:
            curses.curs_set(1)
        except curses.error:
            pass  # some terminals reject cursor visibility changes
        if curses.has_colors():
            curses.start_color()
            curses.use_default_colors()
            resolved = resolve_theme(self.theme, name=self.theme_name,
                                     curses_module=curses)
            for kind, index in _KINDS.items():
                if index and index < max(1, curses.COLOR_PAIRS):
                    curses.init_pair(
                        index,
                        resolved.get(kind,
                                     _color_for(kind, self.theme)), -1)
        screen.keypad(True)
        # Poll instead of blocking forever: the loop redraws ~8x a second so
        # the busy indicator animates while a submit handler runs in a worker.
        screen.timeout(120)
        self.state.say(
            "NoMorals Core — type a message and press Enter, ? for keys, "
            "/help for commands, Ctrl-D to quit, Tab to switch panels."
        )
        try:
            while self._running:
                if self.state.busy:
                    self.state.tick()
                self.draw()
                try:
                    code = screen.get_wch()
                except curses.error:
                    continue
                except KeyboardInterrupt:  # noqa: E106 - deliberate: break the input loop
                    break
                if not isinstance(code, str) and \
                        code == getattr(curses, "KEY_RESIZE", -999):
                    self._last_frame = []  # force a full repaint
                    self._last_size = (0, 0)
                    continue
                key = code if isinstance(code, str) else _key_name(code)
                if not self.handle(key):
                    break
        finally:
            self.state.save_history()
            self.close()
            self._screen = None

    def stop(self) -> None:
        """Stop the input loop (submit lanes finish tracked)."""
        self._running = False

    def close(self) -> None:
        """Stop and shut down the submit pool (idempotent)."""
        self.stop()
        with self._submit_lock:
            pool, self._pool = self._pool, None
        if pool is not None:
            pool.shutdown(wait=False, cancel_futures=False)

    def status(self) -> dict[str, Any]:
        """App census: inflight, watchdog, frame budget, theme."""
        return {"inflight": self.inflight(),
                "watchdog": self.watchdog.status(),
                "frame_budget": self.frame_budget.status(),
                "theme": self.theme_name,
                "bindings": len(self.bindings)}


def _color_for(kind: str, theme: dict[str, Any] | None = None) -> int:
    """Curses colour number for a row kind (theme-aware, bounded)."""
    _require_curses()
    if theme is not None and kind in theme:
        return resolve_theme(theme, curses_module=curses).get(
            kind, curses.COLOR_WHITE)
    return {
        "status": curses.COLOR_WHITE, "input": curses.COLOR_GREEN,
        "error": curses.COLOR_RED, "tool": curses.COLOR_YELLOW,
        "assistant": curses.COLOR_CYAN, "user": curses.COLOR_MAGENTA,
        "help": curses.COLOR_WHITE, "code": curses.COLOR_YELLOW,
        "md_head": curses.COLOR_CYAN, "md_quote": curses.COLOR_BLUE,
        "search": curses.COLOR_BLACK, "search_match": curses.COLOR_YELLOW,
        "palette": curses.COLOR_WHITE, "palette_sel": curses.COLOR_BLACK,
    }.get(kind, curses.COLOR_WHITE)


_KEY_NAMES = {
    curses.KEY_UP: "\x1b[A", curses.KEY_DOWN: "\x1b[B", curses.KEY_LEFT: "\x1b[D",
    curses.KEY_RIGHT: "\x1b[C", curses.KEY_HOME: "\x01", curses.KEY_END: "\x05",
    curses.KEY_BACKSPACE: "\x08", curses.KEY_DC: "\x1b[3~",
    curses.KEY_PPAGE: "u", curses.KEY_NPAGE: "d",
    curses.KEY_F1: "?",
} if curses is not None else {}


def _key_name(code: int) -> str:
    """Translate a curses key code into the escape sequence the model expects."""
    return _KEY_NAMES.get(code, "")


def run(
    context: Any = None,
    *,
    on_submit: Callable[[str], None] | None = None,
    history_path: str | None = None,
    theme: dict[str, Any] | None = None,
    theme_name: str = "default",
) -> int:
    """Start the TUI. Returns 0 on clean exit."""
    _require_curses()
    app = TuiApp(context, on_submit=on_submit,
                 history_path=history_path, theme=theme,
                 theme_name=theme_name)
    try:
        curses.wrapper(app.run)
    except curses.error as exc:  # pragma: no cover - not a terminal
        print(f"could not start the TUI: {exc}", flush=True)
        return 1
    return 0
