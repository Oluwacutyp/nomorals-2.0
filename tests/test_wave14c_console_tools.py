"""Wave 14C console tools surface: dispatch, lanes, transcript."""

from __future__ import annotations

import nomorals.console.tools
from nomorals.console.tools import run_console_tool


def test_views_commands_search_complete():
    views = run_console_tool("views", snapshot={}, views=["status", "jobs"])
    assert views["ok"] and set(views["views"]) == {"status", "jobs"}
    commands = run_console_tool(
        "commands", snapshot={}, commands=["status", "help"])
    assert commands["ok"]
    assert [r["command"] for r in commands["results"]] == ["status", "help"]
    hits = run_console_tool("search", queries=["dash"])
    assert hits["ok"] and hits["hits"]["dash"]
    candidates = run_console_tool("complete", prefixes=["da"])
    assert candidates["ok"] and candidates["candidates"]["da"]


def test_transcript_summary_themes_events():
    transcript = run_console_tool(
        "transcript", events=[{"seq": 0, "ts": 0, "kind": "command",
                               "payload": "status"}],
        format="plain")
    assert transcript["ok"] and "status" in transcript["transcript"]
    summary = run_console_tool(
        "plain_summary", snapshot={"uptime_s": 120,
                                   "llm": {"active": "m"}})
    assert summary["ok"] and "brain: m" in summary["summary"]
    assert run_console_tool("themes")["themes"]
    assert run_console_tool("event_stats")["events"]["pushed"] >= 0
    assert run_console_tool("bogus")["ok"] is False


def test_register_shape():
    registered = {}

    class Registry:
        def register(self, name, **kwargs):
            def deco(fn):
                registered[name] = fn
                return fn
            return deco

    tools = nomorals.console.tools.register(Registry())
    assert set(tools) == {"console", "console_department"}
    assert registered["console"]("themes")["ok"]
