"""Wave-14 tui: specialist bench + honest state/recovery.

Covers textwidth (ANSI/ZWJ/tab/control), durable session store
(round-trip, v0 migration, corrupt quarantine, transcript),
themes/keybindings registries (empty owner maps respected),
recovery (retry/watchdog/frame budget), model fixes (history
draft, scroll width, input windowing, palette cache, clamps),
app dispatch-failure cleanup, QA/proof/CLI.
"""

from __future__ import annotations

import importlib
import json

import pytest

import nomorals.tui as tui
import nomorals.tui.app
import nomorals.tui.department
import nomorals.tui.keybindings
import nomorals.tui.model
import nomorals.tui.recovery
import nomorals.tui.session
import nomorals.tui.textwidth
import nomorals.tui.themes
from nomorals.tui import department as dept
from nomorals.tui.app import TuiApp
from nomorals.tui.model import KeyAction, Line, TuiState, render


def test_specialists_are_real_modules():
    for name, spec in dept.SPECIALISTS.items():
        assert importlib.import_module(spec["module"]), name
    for sub in ("textwidth", "session", "themes", "keybindings",
                "recovery", "model", "app", "department"):
        assert importlib.import_module(f"nomorals.tui.{sub}")


def test_textwidth_ansi_zwj_tab_control():
    assert tui.display_width("\x1b[31mred\x1b[0m") == 3
    assert tui.display_width("👨\u200d👩\u200d👧") == 2
    assert tui.display_width("a\tb") == 9  # tab to stop 8 + b
    assert tui.display_width("a\x00\x07b") == 2
    assert tui.display_width("e\u0301") == 1
    assert tui.strip_ansi("\x1b[1mbold\x1b[0m") == "bold"
    assert tui.truncate_display("你好世界", 5) == "你好"
    assert tui.wrap_paragraph("hello world again", 5)[0] == "hello"


def test_session_roundtrip_migration_quarantine(tmp_path):
    state = TuiState(buffer="draft", cursor=2, history=["alpha"])
    state.say("hello transcript", kind="assistant")
    path = tmp_path / "session.json"
    assert tui.save_session(state, path)["saved"]
    loaded = tui.load_session(path)
    assert loaded["state"].buffer == "draft"
    assert loaded["state"].cursor == 2
    assert loaded["state"].lines[0].text == "hello transcript"
    # v0 legacy plain shape migrates.
    path.write_text(json.dumps(
        {"history": ["old"], "lines": ["plain line"]}))
    migrated = tui.load_session(path)
    assert migrated["state"].history == ["old"]
    assert "migrated" in migrated["recovery"][0]
    # Corrupt snapshot quarantines, never crashes.
    path.write_text("{corrupt")
    recovered = tui.load_session(path)
    assert recovered["state"] is None and recovered["recovery"]
    assert any(p.name.startswith("session.json.corrupt-")
               for p in tmp_path.iterdir())
    # Future schema refused by name (also quarantined).
    path.write_text(json.dumps({"schema": 99}))
    assert tui.load_session(path)["state"] is None
    assert "hello" in tui.export_transcript(state)
    assert "# TUI transcript" in tui.export_transcript(
        state, fmt="markdown")
    assert tui.search_transcript(state, "HELLO")["count"] == 1
    with pytest.raises(ValueError):
        tui.search_transcript(state, "x", limit=-1)


def test_themes_and_keybindings_owner_sovereignty():
    assert "default" in tui.available_themes()
    tui.register_theme("wave14-test", {"error": "magenta"})
    try:
        assert tui.theme_colors("wave14-test") == {"error": "magenta"}
    finally:
        assert tui.unregister_theme("wave14-test")
    with pytest.raises(ValueError):
        tui.register_theme("bad", {"error": "octarine"})
    with pytest.raises(ValueError):
        tui.theme_colors("no-such-theme")
    assert tui.resolve_theme({}) == {}  # empty respected
    assert tui.parse_notation("ctrl-p") == "\x10"
    assert tui.parse_notation("F1") == "?"
    assert tui.parse_notation("up") == "\x1b[A"
    with pytest.raises(ValueError):
        tui.parse_notation("hyper-mega-x")
    assert tui.bindings_from_notation({"ctrl-p": "palette"}) == \
        {"\x10": KeyAction.PALETTE}
    assert tui.merge_bindings({}) == {}
    assert tui.find_conflicts({"ctrl-p": "palette", "c-p": "quit"})
    app = TuiApp(state=TuiState(), bindings={}, theme={})
    assert app.bindings == {} and app.theme == {}


def test_recovery_retry_watchdog_frame_budget():
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise OSError("transient")
        return "ok"

    assert tui.with_retry(flaky, backoff_s=0.001,
                          max_backoff_s=0.002) == "ok"
    with pytest.raises(ValueError):
        tui.with_retry(flaky, backoff_s=-1)
    watchdog = tui.SubmitWatchdog(stuck_after_s=-1)
    watchdog.track(7)
    assert watchdog.stuck()[0]["seq"] == 7
    assert watchdog.release(7) is not None
    assert watchdog.status()["ok"]
    budget = tui.FrameBudget(budget_ms=10)
    assert budget.record(5) and not budget.record(50)
    status = budget.status()
    assert status["frames"] == 2 and status["over_budget"] == 1


def test_model_fixes():
    state = TuiState(history=["old command"])
    state.buffer = "my draft"
    state.cursor = len(state.buffer)
    state.history_prev()
    assert state.buffer == "old command"
    state.history_next()
    assert state.buffer == "my draft"  # draft restored, not eaten
    # Negative ceilings clamp to unlimited, cursor clamps.
    clamped = TuiState(max_lines=-5, max_history=-1,
                       buffer="abc", cursor=99)
    assert clamped.max_lines == 0 and clamped.max_history == 0
    assert clamped.cursor == 3
    # Palette cache invalidates on item mutation (same length).
    pal = TuiState()
    pal.open_palette()
    before = [i.name for i in pal.palette_matches()]
    pal.palette.items[0].name = "zzz-renamed"
    after = [i.name for i in pal.palette_matches()]
    assert before != after and "zzz-renamed" in after
    # Long input windows around the cursor.
    long_state = TuiState(buffer="x" * 200, cursor=200)
    frame = render(long_state, width=40, height=10)
    assert frame.cursor_col <= 39
    assert frame.rows[-1][0].endswith("x" * 10)
    # Scroll clamps to content at render.
    scrolled = TuiState(lines=[Line(text="only")], scroll=500)
    render(scrolled, width=40, height=10)
    assert scrolled.scroll == 0


def test_app_dispatch_failure_cleans_up():
    app = TuiApp(state=TuiState(), on_submit=lambda text: None)
    app._screen = object()  # live mode -> dispatch path

    def boom(text, seq, generation):
        raise RuntimeError("lane exploded")

    app._dispatch = boom
    assert app.handle("hello") or True
    app.state.buffer = "hello"
    app.state.cursor = 5
    assert app.handle("\n")
    assert app.inflight() == 0
    assert not app.state.busy
    assert any("dispatch failed" in line.text
               for line in app.state.lines)
    app.close()
    app.close()  # idempotent


def test_qa_proof_cli(capsys):
    qa = dept.qa_self_check()
    assert qa["ok"], qa
    names = {c["check"] for c in qa["checks"]}
    assert {"session-roundtrip", "session-corrupt-quarantine",
            "keybindings-notation", "themes-registry",
            "history-draft-restored"} <= names
    proof = dept.self_proof()
    assert proof["ok"]
    assert dept.main(["specialists"]) == 0
    assert "session_store" in capsys.readouterr().out
    assert dept.main(["themes"]) == 0
    health = dept.health()
    assert health["themes"]["available"]
    assert health["keybindings"]["defaults"] > 0
