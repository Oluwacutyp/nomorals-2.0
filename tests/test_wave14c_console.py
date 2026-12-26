"""Wave 14C console: command-lane honesty, transcript, recording bounds."""

from __future__ import annotations

import json
import time

import nomorals.console
import nomorals.console.alerts
import nomorals.console.avatar
import nomorals.console.banner
import nomorals.console.cockpit
import nomorals.console.commands
import nomorals.console.costmeter
import nomorals.console.dashboard
import nomorals.console.debug
import nomorals.console.department
import nomorals.console.discovery
import nomorals.console.failures
import nomorals.console.godconsole
import nomorals.console.palette
import nomorals.console.recording
import nomorals.console.termux
import nomorals.console.themes
import nomorals.console.transcript
import nomorals.console.tui_facade
import nomorals.console.widgets
from nomorals.console.godconsole import GodConsole
from nomorals.console.palette import strip_ansi, visible_width
from nomorals.console.recording import SessionRecorder
from nomorals.console.transcript import (
    export_transcript,
    plain_summary,
    render_many,
    transcript_stats,
)


def test_failed_command_counts_failed_not_completed():
    def handler(cmd):
        if cmd == "boom":
            raise RuntimeError("kaput")
        return f"out:{cmd}"

    gc = GodConsole(snapshot=lambda: {}, on_command=handler,
                    command_grace_s=0.01)
    try:
        gc.submit_command("ok")
        gc.submit_command("boom")
        assert gc.wait_idle(timeout=2.0)
        stats = gc.command_stats()
        assert stats["completed"] == 1
        assert stats["failed"] == 1
        assert any("error: kaput" in line for line in gc._output_lines)
    finally:
        gc.close()


def test_slow_command_never_blocks_and_cancel_pending():
    gc = GodConsole(
        snapshot=lambda: {},
        on_command=lambda c: (time.sleep(0.3), f"out:{c}")[1],
        command_grace_s=0.0)
    try:
        started = time.perf_counter()
        for i in range(6):
            gc.submit_command(f"cmd{i}")
        assert time.perf_counter() - started < 0.15
        cancelled = gc.cancel_pending()
        assert gc.wait_idle(timeout=2.0)
        stats = gc.command_stats()
        assert stats["completed"] + stats["cancelled"] >= 6
        assert cancelled >= 0
    finally:
        gc.close()


def test_truncate_ansi_and_wide_safe():
    gc = GodConsole(snapshot=lambda: {}, on_command=lambda c: c)
    try:
        line = "\x1b[36mhello world this is long\x1b[0m"
        out = gc._truncate(line, 8)
        assert visible_width(out) <= 8
        assert "hello" in strip_ansi(out)
        wide = gc._truncate("日本語テストです", 6)
        assert visible_width(wide) <= 6
    finally:
        gc.close()


def test_transcript_export_and_plain_summary():
    recorder = SessionRecorder()
    recorder.record_event("command", "status")
    recorder.record_event("output", "\x1b[32mgreen\x1b[0m")
    markdown = export_transcript(recorder, format="markdown")
    assert "**command**" in markdown and "status" in markdown
    plain = export_transcript(recorder, format="plain")
    assert "\x1b" not in plain and "green" in plain
    payload = json.loads(export_transcript(recorder, format="json"))
    assert payload["stats"]["events"] == 2
    assert transcript_stats(recorder)["by_kind"]["command"] == 1
    summary = plain_summary({"uptime_s": 3660,
                             "llm": {"active": "model-x"},
                             "traffic": {"messages": 7}})
    assert "model-x" in summary and "\x1b" not in summary
    many = render_many([recorder, recorder], format="plain", workers=2)
    assert len(many) == 2 and many[0] == many[1]
    assert nomorals.console.transcript.demo()["ok"]
    assert nomorals.console.transcript.doctor()["ok"]


def test_recording_bounded_and_atomic(tmp_path):
    recorder = SessionRecorder(max_events=5)
    for i in range(9):
        recorder.record_event("tick", i)
    stats = recorder.stats()
    assert stats["retained"] == 5 and stats["dropped"] == 4
    path = recorder.save(tmp_path / "session.json")
    loaded = SessionRecorder.load(path)
    assert len(loaded) == 5
    assert [e["payload"] for e in loaded.events()] == [4, 5, 6, 7, 8]


def test_department_surface():
    dept = nomorals.console.department
    assert dept.tool_spec()["name"] == "console_department"
    assert "transcript" in dept.SPECIALISTS
    health = dept.health()
    assert health["ok"] and "transcript" in health["specialists"]
    assert json.dumps(health, default=str)
