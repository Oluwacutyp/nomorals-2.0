"""Per-control audit for the console rebuild (owner specs Oct 2026).

Grok layout: fixed regions, one status block, single paint path,
logs muted by default, width-aware truncation, live refresh.
Gemini cyber-stealth: cyan #00F0FF, amber #FFB000, icy #A3B8CC,
compact mark, stdlib ANSI only. Every visible control must trigger
a real function; decorative/fake controls are removed, not repaired.
"""
import io
import os
import shutil
import unittest.mock as mock

from nomorals.console.commands import ConsoleCommands
from nomorals.console.godconsole import GodConsole
from nomorals.console.palette import (
    STEALTH_CYAN,
    STEALTH_TEXT,
    strip_ansi,
    visible_width,
)
from nomorals.console.widgets import GodScreen


def _gc(snapshot=None, on_command=None, **kw):
    gc = GodConsole(snapshot=snapshot or (lambda: {"uptime_s": 65}),
                    on_command=on_command, **kw)
    gc._color = True
    gc._width, gc._height = 80, 24
    return gc


def _frame_lines(gc):
    raw = gc._render_frame()
    body = raw.split("\x1b[H", 1)[-1]
    return raw, [ln.replace("\x1b[K", "") for ln in body.split("\n")]


# ── GodConsole: palette / layout / single paint ──

def test_godconsole_frame_uses_stealth_truecolor():
    raw, _ = _frame_lines(_gc())
    assert STEALTH_CYAN in raw
    assert STEALTH_TEXT in raw
    assert "﹝◉﹞" in strip_ansi(raw)


def test_godconsole_one_snapshot_per_frame():
    calls = []
    gc = _gc(snapshot=lambda: calls.append(1) or {"uptime_s": 1})
    gc._render_frame()
    assert len(calls) == 1


def test_godconsole_every_line_fits_width():
    for w in (40, 50, 80, 120):
        gc = _gc(snapshot=lambda: {
            "uptime_s": 99999, "llm": {"active": "x" * 60},
            "traffic": {"messages": 123456}})
        gc._width = w
        gc.push_event("e" * 200)
        gc._logs_muted = False
        _, lines = _frame_lines(gc)
        for ln in lines:
            assert visible_width(ln) <= w, (w, repr(ln))


def test_godconsole_logs_muted_by_default_owner_breaks_mute():
    gc = _gc()
    gc.push_event("background noise line")
    _, lines = _frame_lines(gc)
    text = strip_ansi("\n".join(lines))
    assert "background noise line" not in text
    assert "muted" in text
    gc.push_event("owner urgent line", owner=True)
    _, lines = _frame_lines(gc)
    assert "owner urgent line" in strip_ansi("\n".join(lines))


def test_godconsole_l_key_toggles_logs():
    gc = _gc()
    gc.push_event("background noise line")
    assert gc._handle_key("l") is True
    _, lines = _frame_lines(gc)
    assert "background noise line" in strip_ansi("\n".join(lines))
    assert gc._handle_key("l") is True
    _, lines = _frame_lines(gc)
    assert "background noise line" not in strip_ansi("\n".join(lines))


def test_godconsole_status_hints_name_every_key():
    _, lines = _frame_lines(_gc())
    text = strip_ansi("\n".join(lines))
    for hint in ("[1]status", "[2]games", "[3]jobs", "[4]brain",
                 "[5]adapters", "[6]health", "[d]debug", "[l]logs",
                 "[q]quit"):
        assert hint in text


# ── GodConsole: controls wired to real functions ──

def test_godconsole_view_keys_switch_real_views():
    gc = _gc()
    for key, view in {"1": "status", "2": "games", "3": "jobs",
                      "4": "brain", "5": "adapters", "6": "health",
                      "d": "debug"}.items():
        assert gc._handle_key(key) is True
        assert gc._view == view
        gc._render_frame()  # renders that view without error


def test_godconsole_quit_keys():
    gc = _gc()
    assert gc._handle_key("q") is False
    gc = _gc()
    assert gc._handle_key("\x1b") is False


def test_godconsole_submit_dispatches_to_handler():
    seen = []
    gc = _gc(on_command=lambda cmd: seen.append(cmd) or "real result")
    for ch in "status":
        gc._handle_key(ch)
    gc._handle_key("\r")
    assert gc.wait_idle(2.0)
    assert seen == ["status"]
    assert any("real result" in ln for ln in gc._output_lines)
    gc.close()


def test_godconsole_no_handler_is_honest_not_echo():
    gc = _gc(on_command=None)
    gc.submit_command("hello")
    assert gc.wait_idle(2.0)
    joined = "\n".join(gc._output_lines)
    assert "echo:" not in joined
    assert "no command handler" in joined
    gc.close()


def test_unknown_console_command_not_faked_as_sent():
    cc = ConsoleCommands(lambda: {})
    out = cc._handle_console_command("frobnicate everything")
    assert "sent to Devon" not in out
    assert "help" in out


def test_console_commands_all_dispatch_real():
    cc = ConsoleCommands(lambda: {"uptime_s": 5})
    for cmd in ("status", "jobs", "schedule", "theme", "palette",
                "banner", "tip", "uptime", "errors", "slow", "llm",
                "log", "history", "clear", "cls", "help", "dashboard",
                "dash"):
        out = cc.handle(cmd)
        assert out, cmd


# ── GodScreen: controls wired ──

def _screen():
    out = io.StringIO()
    s = GodScreen(interval=0.1, snapshot=lambda: {"uptime_s": 5},
                  color=True, out=out)
    return s, out


def test_godscreen_esc_clears_filter_before_quit():
    s, _ = _screen()
    s._feed_filter = "ade"
    assert s._handle_nav_key("esc") is True
    assert s._feed_filter == ""
    assert s._handle_nav_key("esc") is False


def test_godscreen_theme_key_changes_frame():
    s, out = _screen()
    with mock.patch.object(shutil, "get_terminal_size",
                           return_value=(80, 24)):
        s._render_frame()
        before = out.getvalue()
        out.truncate(0)
        out.seek(0)
        old = os.environ.get("NM_CONSOLE_THEME")
        try:
            s._handle_nav_key("t")
            s._render_frame()
            after = out.getvalue()
        finally:
            if old is None:
                os.environ.pop("NM_CONSOLE_THEME", None)
            else:
                os.environ["NM_CONSOLE_THEME"] = old
    assert before != after


def test_godscreen_interval_and_scroll_keys():
    s, _ = _screen()
    s.interval = 2.0
    s._handle_nav_key("+")
    assert s.interval == pytest_approx(2.5)
    s._handle_nav_key("-")
    assert s.interval == pytest_approx(2.0)
    s._handle_nav_key("j")
    assert s._feed_offset == 3
    s._handle_nav_key("k")
    assert s._feed_offset == 0
    s._handle_nav_key("j")
    s._handle_nav_key("G")
    assert s._feed_offset == 0


def pytest_approx(v):
    import pytest
    return pytest.approx(v)
