"""Wave 157: macros parity composition."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from nomorals.tools import macros
from nomorals.tools.macros import format_macros_query, macros_query


class _DB:
    def __init__(self, path):
        self.path = str(path)
        conn = sqlite3.connect(self.path)
        conn.execute(
            "CREATE TABLE macros (id TEXT PRIMARY KEY, name TEXT, "
            "description TEXT, steps TEXT, created_at REAL, runs INT, "
            "last_run REAL, last_result TEXT)")
        conn.commit()
        conn.close()

    def _c(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def query(self, q, params=()):
        conn = self._c()
        try:
            return [dict(r) for r in conn.execute(q, params)]
        finally:
            conn.close()

    def query_one(self, q, params=()):
        conn = self._c()
        try:
            row = conn.execute(q, params).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def execute(self, q, params=()):
        conn = self._c()
        try:
            conn.execute(q, params)
            conn.commit()
        finally:
            conn.close()

    @contextmanager
    def transaction(self):
        yield self


class _Registry:
    def __init__(self):
        self.tools = {"echo_tool": lambda **kw: "hi there"}
        self.registered = {}

    def names(self):
        return set(self.tools) | set(self.registered)

    def register(self, name, **kw):
        def deco(fn):
            self.registered[name] = fn
            return fn
        return deco

    def unregister(self, name):
        self.registered.pop(name, None)

    def call(self, tool, actor=None, **kw):
        try:
            return SimpleNamespace(ok=True, value=self.tools[tool](**kw),
                                   error=None)
        except Exception as exc:  # noqa: BLE001
            return SimpleNamespace(ok=False, value=None, error=exc)


@pytest.fixture(autouse=True)
def _clean_recorder():
    with macros._recorder_lock:
        macros._active.clear()
    yield
    with macros._recorder_lock:
        macros._active.clear()


def _ctx(tmp_path):
    return SimpleNamespace(db=_DB(tmp_path / "m.db"))


def test_home_actions_paged_no_store(tmp_path):
    out = macros_query("actions", home=str(tmp_path), limit=5, offset=5)
    assert out["ok"] and out["total"] == 15
    assert out["count"] == 5 and out["has_more"]
    page1 = macros_query("actions", limit=5)
    assert not {r["name"] for r in out["catalogue"]} & {
        r["name"] for r in page1["catalogue"]}
    assert "delete" in out["post_only"] and "run" in out["post_only"]
    assert not (tmp_path / "data").exists()
    assert "Macros" in format_macros_query(out)


def test_status_no_store_named_not_created(tmp_path):
    out = macros_query("status", home=str(tmp_path))
    assert out["ok"] and out["store"] == "unavailable"
    assert out["macros"] == [] and not (tmp_path / "data").exists()
    assert "Not recording" in format_macros_query(out)
    out = macros_query("list", home=str(tmp_path))
    assert not out["ok"] and out["error_kind"] == "unavailable"


def test_validation_before_touch(tmp_path):
    for kw in ({"action": "nope"},
               {"action": "list", "limit": True},
               {"action": "list", "offset": -1},
               {"action": "show"},
               {"action": "show", "name": "bad name!"},
               {"action": "step"},
               {"action": "checkpoint"},
               {"action": "import"},
               {"action": "export", "name": "x", "format": "xml"},
               {"action": "delete", "name": "x", "confirm": "yes"},
               {"action": "step", "tool": "echo_tool", "args": [1]}):
        out = macros_query(home=str(tmp_path), **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", kw
    assert not (tmp_path / "data").exists()


def test_record_save_list_show_paged(tmp_path):
    ctx, reg = _ctx(tmp_path), _Registry()
    assert macros_query("start", name="flow",
                        description="demo")["ok"]
    assert macros_query("step", tool="echo_tool",
                        args={"a": 1})["steps"] == 1
    assert macros_query("checkpoint", description="says hi",
                        tool="echo_tool",
                        expect_contains="hi")["ok"]
    out = macros_query("stop", context=ctx, registry=reg)
    assert out["ok"] and out["saved"] == "flow" and out["callable"]
    assert "macro_flow" in reg.registered
    listed = macros_query("list", context=ctx, limit=1)
    assert listed["ok"] and listed["macros"][0]["name"] == "flow"
    shown = macros_query("show", context=ctx, name="flow",
                         limit=1, offset=1)
    assert shown["total"] == 2 and shown["count"] == 1
    assert shown["steps"][0]["tool"] == "__checkpoint__"
    assert "flow" in format_macros_query(listed)


def test_run_needs_registry_then_replays(tmp_path):
    ctx, reg = _ctx(tmp_path), _Registry()
    macros_query("start", name="flow")
    macros_query("step", tool="echo_tool")
    macros_query("stop", context=ctx, registry=reg)
    out = macros_query("run", context=ctx, name="flow")
    assert not out["ok"] and out["error_kind"] == "unavailable"
    out = macros_query("run", context=ctx, registry=reg, name="flow")
    assert out["ok"] and out["replay_ok"] and "ok" in out["summary"]
    assert "flow" in format_macros_query(out)


def test_export_import_delete_confirm(tmp_path):
    ctx, reg = _ctx(tmp_path), _Registry()
    macros_query("start", name="flow")
    macros_query("step", tool="echo_tool")
    macros_query("stop", context=ctx, registry=reg)
    exported = macros_query("export", context=ctx, name="flow")
    assert exported["ok"] and '"flow"' in exported["text"]
    out = macros_query("delete", context=ctx, registry=reg, name="flow")
    assert not out["ok"] and out["error_kind"] == "refused"
    assert macros_query("show", context=ctx, name="flow")["ok"]
    out = macros_query("delete", context=ctx, registry=reg, name="flow",
                       confirm=True)
    assert out["ok"] and "macro_flow" not in reg.registered
    gone = macros_query("show", context=ctx, name="flow")
    assert not gone["ok"] and gone["error_kind"] == "not_found"
    back = macros_query("import", context=ctx, registry=reg,
                        text=exported["text"])
    assert back["ok"] and back["saved"] == "flow"


def test_step_without_recording_and_continue(tmp_path):
    ctx, reg = _ctx(tmp_path), _Registry()
    out = macros_query("step", tool="echo_tool")
    assert not out["ok"] and out["error_kind"] == "refused"
    macros_query("start", name="flow")
    macros_query("step", tool="echo_tool", args={"a": 1})
    macros_query("stop", context=ctx, registry=reg)
    out = macros_query("continue", context=ctx, name="flow")
    assert out["ok"] and out["continued_from"] == 1
    macros_query("step", tool="echo_tool", args={"a": 2})
    # no registry: saved honestly, not callable on this surface
    out = macros_query("stop", context=ctx)
    assert out["ok"] and out["callable"] is False
    assert macros_query("show", context=ctx,
                        name="flow")["total"] == 2
