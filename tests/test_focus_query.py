"""Wave 222: focus parity composition."""
from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.focus.service import FocusService, handle_focus_command
from nomorals.focus.sessions import FocusSession, FocusTimer
from nomorals.tools.focus_standalone import (
    FOCUS_QUERY_ACTIONS, focus_is_write, focus_query, focus_tool,
    format_focus_query, register)


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def _seed(tmp_path, rows):
    data = tmp_path / "data"
    data.mkdir(parents=True, exist_ok=True)
    (data / "focus.json").write_text(
        json.dumps({"sessions": rows}), encoding="utf-8")


def test_catalogue_status_reads_paged_create_nothing(
        tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    out = focus_query("actions", context=ctx, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(FOCUS_QUERY_ACTIONS) == 14
    assert out["has_more"]
    names = []
    for offset in range(0, 14, 5):
        page = focus_query("actions", context=ctx,
                           limit=5, offset=offset)
        names += [r["name"] for r in page["catalogue"]]
    assert names == list(FOCUS_QUERY_ACTIONS)
    assert focus_is_write("start") and focus_is_write("attach")
    assert not focus_is_write("sessions")
    assert not focus_is_write(42)
    status = focus_query("status", context=ctx)
    assert status["ok"] and status["state"] == "idle"
    assert "no focus session running" in status["reply"]
    assert focus_query("sessions", context=ctx)["total"] == 0
    assert focus_query("today", context=ctx)["sessions_today"] == 0
    # Reads created nothing.
    assert list(tmp_path.iterdir()) == []
    # Home: explicit > context > NM_HOME > legacy NOMORALS_HOME >
    # ~/.nomorals; a blank NM_HOME is no home, never the cwd.
    explicit = tmp_path / "explicit"
    from_env = tmp_path / "env"
    legacy = tmp_path / "legacy"
    monkeypatch.setenv("NM_HOME", str(from_env))
    monkeypatch.setenv("NOMORALS_HOME", str(legacy))
    assert focus_query("home", context=ctx,
                       home=str(explicit))["home"] == str(explicit)
    assert focus_query("home", context=ctx)["home"] == str(tmp_path)
    assert focus_query("home")["home"] == str(from_env)
    monkeypatch.setenv("NM_HOME", "   ")
    assert focus_query("home")["home"] == str(legacy)
    monkeypatch.setenv("NOMORALS_HOME", "  ")
    assert focus_query("home")["home"] == os.path.expanduser(
        "~/.nomorals")
    assert list(tmp_path.iterdir()) == []


def test_validation_before_store_touched(tmp_path):
    ctx = _ctx(tmp_path)
    bad = [
        dict(action=42), dict(action="teleport-secret"),
        dict(action="actions", limit=True),
        dict(action="actions", limit=1.5),
        dict(action="actions", limit=0),
        dict(action="actions", offset=-1),
        dict(action="actions", offset="1"),
        dict(action="status", query=42),
        dict(action="status", query="secret"),
        dict(action="status", label="secret"),
        dict(action="start", note="secret"),
        dict(action="start", label=["a", "b"]),
        dict(action="start", label=42),
        dict(action="start", mix_title="secret"),
        dict(action="stop", label="secret"),
        dict(action="attach"),
        dict(action="attach", mix_id="  "),
        dict(action="attach", mix_id=["m"]),
        dict(action="session"),
        dict(action="session", session_id=42),
        dict(action="pause", query="secret"),
        dict(action="status", home=""),
        dict(action="status", home=42),
    ]
    for kwargs in bad:
        out = focus_query(context=ctx, **kwargs)
        assert out["ok"] is False, kwargs
        assert out["error_kind"] == "bad_input", kwargs
        assert "secret" not in out["error"], kwargs
        assert "secret" not in out["reply"], kwargs
    assert list(tmp_path.iterdir()) == []
    # "false" is a real label text, never truthiness-laundered.
    out = focus_query("start", context=ctx, label="false")
    assert out["ok"] and out["session"]["label"] == "false"


def test_lifecycle_persist_prefix_and_refusals(tmp_path):
    ctx = _ctx(tmp_path)
    out = focus_query("start", context=ctx, label="Deep work",
                      mix_id="mfp-1", mix_title="Mix One")
    assert out["ok"] and out["reply"] == "focus started (Deep work)."
    sid = out["session"]["id"]
    assert (tmp_path / "data" / "focus.json").is_file()
    assert str(tmp_path) not in json.dumps(out)
    again = focus_query("start", context=ctx, label="Other")
    assert again["ok"] is False
    assert again["error_kind"] == "refused"
    assert focus_query("pause", context=ctx)["session"]["status"] \
        == "paused"
    assert focus_query("pause", context=ctx)["error_kind"] == "refused"
    assert focus_query("resume", context=ctx)["ok"]
    out = focus_query("interrupt", context=ctx, note="doorbell")
    assert out["session"]["interruptions"] == 1
    out = focus_query("attach", context=ctx, mix_id="mfp-2")
    assert out["ok"] and out["session"]["mix_id"] == "mfp-2"
    # Unique prefix resolves; unknown is not_found.
    shown = focus_query("session", context=ctx, session_id=sid[:8])
    assert shown["ok"] and shown["session"]["id"] == sid
    missing = focus_query("session", context=ctx,
                          session_id="fc-nope")
    assert missing["error_kind"] == "not_found"
    out = focus_query("stop", context=ctx, note="done")
    assert out["ok"] and "stopped (Deep work)" in out["reply"]
    assert focus_query("stop", context=ctx)["error_kind"] == "refused"
    assert focus_query("pause", context=ctx)["error_kind"] == "refused"
    # Persisted across a fresh read of the same store.
    status = focus_query("status", context=ctx)
    assert status["state"] == "idle" and status["sessions_total"] == 1
    assert format_focus_query(status) == status["reply"]
    assert format_focus_query({"ok": False, "error": "x"}) == "x"
    assert format_focus_query(None) == "focus: no result"


def test_sessions_today_paged_no_repeat_skip(tmp_path):
    import time
    now = time.time()
    rows = []
    for i in range(5):
        rows.append({
            "id": f"fc-{i:04d}", "label": f"label-{i % 2}",
            "started_at": now - 3600 + i * 600,
            "ended_at": now - 3300 + i * 600, "pauses": [],
            "status": "done", "interruptions": i, "notes": []})
    _seed(tmp_path, rows)
    ctx = _ctx(tmp_path)
    seen = []
    for offset in range(0, 5, 2):
        page = focus_query("sessions", context=ctx, limit=2,
                           offset=offset)
        assert page["count"] == len(page["sessions"])
        seen += [r["id"] for r in page["sessions"]]
    assert seen == [f"fc-{i:04d}" for i in reversed(range(5))]
    filtered = focus_query("sessions", context=ctx, query="label-1")
    assert filtered["total"] == 2
    today = focus_query("today", context=ctx, limit=1)
    assert today["total"] == 2 and today["count"] == 1
    assert today["has_more"] and today["sessions_today"] == 5
    rest = focus_query("today", context=ctx, limit=1, offset=1)
    assert rest["by_label"][0]["label"] != today["by_label"][0]["label"]
    # Ambiguous prefix refuses; it never picks one silently.
    amb = focus_query("session", context=ctx, session_id="fc-000")
    assert amb["ok"] is False and amb["error_kind"] == "refused"
    week = focus_query("week", context=ctx)
    assert week["ok"] and "week" in week["reply"].lower()
    assert isinstance(week["review_data"], dict)
    month = focus_query("month", context=ctx)
    assert month["ok"] and month["reply"]


def test_corrupt_garbage_symlink_and_rollback(tmp_path):
    ctx = _ctx(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    store = data / "focus.json"
    store.write_bytes(b"{not json secret")
    status = focus_query("status", context=ctx)
    assert status["ok"] and status["store_corrupt"] is True
    assert "damaged" in status["reply"]
    assert "secret" not in json.dumps(status)
    # Reads never overwrite the damaged bytes.
    assert store.read_bytes() == b"{not json secret"
    out = focus_query("start", context=ctx, label="Fresh")
    assert out["ok"] and out["quarantined"] == "focus.json.corrupt"
    assert (data / "focus.json.corrupt").read_bytes() == \
        b"{not json secret"
    assert json.loads(store.read_text())["sessions"][0]["label"] \
        == "Fresh"
    # Garbage rows drop + count; valid rows survive uncoerced.
    _seed(tmp_path, [
        {"id": "fc-good", "label": "good", "started_at": 10,
         "ended_at": 70, "pauses": [], "status": "done",
         "interruptions": 0, "notes": []},
        {"id": "fc-good", "label": "dupe", "status": "done",
         "ended_at": 5},
        {"id": "", "label": "no id"},
        {"id": "fc-notes", "notes": "char-split-me"},
        {"id": "fc-paused", "status": "paused", "pauses": []},
        {"id": "fc-bool", "interruptions": True},
        "not-a-row",
    ])
    status = focus_query("status", context=ctx)
    assert status["sessions_total"] == 1
    assert status["dropped_rows"] == 6
    assert "dropped and counted" in status["reply"]
    with pytest.raises(ValueError):
        FocusSession.from_dict({"id": "fc-x", "notes": "abc"})
    assert FocusSession.from_dict(
        {"id": "fc-old", "label": "old"}).mix_id == ""
    # Symlinked store refuses, target untouched.
    target = tmp_path / "elsewhere.json"
    target.write_text('{"sessions": []}', encoding="utf-8")
    store.unlink()
    store.symlink_to(target)
    out = focus_query("status", context=ctx)
    assert out["ok"] is False and out["error_kind"] == "refused"
    assert "symlink" in out["error"]
    assert target.read_text() == '{"sessions": []}'
    store.unlink()
    # A failed save rolls the mutation back (no memory/disk split).
    timer = FocusTimer(str(store))
    timer.start(label="Kept", ts=1000.0)
    timer.stop(ts=1060.0)
    real_save = timer._save
    timer._save = lambda: (_ for _ in ()).throw(
        OSError("disk full secret"))
    with pytest.raises(OSError):
        timer.start(label="Lost", ts=2000.0)
    assert [s.label for s in timer.sessions.values()] == ["Kept"]
    timer._save = real_save
    # Same label + same instant mints distinct ids, never overwrites.
    timer.start(label="Kept", ts=1000.0)
    ids = [s.id for s in timer.sessions.values()]
    assert len(ids) == len(set(ids)) == 2


def test_endpoint_get_reads_post_writes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    monkeypatch.delenv("NOMORALS_HOME", raising=False)
    svc = DevonEndpoints.__new__(DevonEndpoints)

    def call(command, src):
        request = SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=src if command == "GET" else {},
            json=lambda: src)
        return svc.h_devon_focus(request)

    status, _, body = call("GET", {"action": "actions",
                                   "limit": "2", "offset": "2"})
    assert status == 200
    payload = json.loads(body)
    assert payload["count"] == 2 and payload["total"] == 14
    status, _, body = call("GET", {"action": "status"})
    assert json.loads(body)["state"] == "idle"
    assert list(tmp_path.iterdir()) == []
    status, _, body = call(
        "POST", {"action": "start", "label": "Deep work"})
    assert status == 200
    sid = json.loads(body)["session"]["id"]
    status, _, body = call(
        "GET", {"action": "session", "session_id": sid[:8]})
    assert json.loads(body)["session"]["id"] == sid
    status, _, body = call("POST", {"action": "stop",
                                    "note": "done"})
    assert status == 200
    for command, src, want in (
            ("GET", {"action": "start", "label": "secret"}, 400),
            ("GET", {"action": "start"}, 400),
            ("GET", {"action": "pause"}, 400),
            ("GET", {"action": "stop", "note": "secret"}, 400),
            ("GET", {"action": "attach", "mix_id": "m"}, 400),
            ("GET", {"action": "sessions", "limit": "0"}, 400),
            ("GET", {"action": "sessions", "limit": "abc"}, 400),
            ("GET", {"action": "session",
                     "session_id": "fc-nope"}, 404),
            ("POST", {"action": "start", "label": ["a"]}, 400),
            ("POST", {"action": "status", "bogus": 1}, 400),
            ("POST", {"action": 42}, 400),
            ("POST", {"action": "pause"}, 403)):
        with pytest.raises(HttpError) as caught:
            call(command, src)
        assert caught.value.status == want, (command, src)
        assert "secret" not in str(caught.value)


def test_brain_cli_chat_legacy_delegate(tmp_path, monkeypatch):
    captured = {}

    class FakeRegistry:
        context = _ctx(tmp_path)

        def register(self, name, **kwargs):
            def deco(fn):
                captured[name] = (kwargs, fn)
                return fn
            return deco

    register(FakeRegistry())
    _, fn = captured["focus"]
    assert fn(action="status")["state"] == "idle"
    out = fn(action="start", params={"label": "Writing"})
    assert out["ok"] and out["session"]["status"] == "active"
    assert fn(action="interrupt",
              params={"note": "ping"})["ok"]
    bad = fn(action="start", params={"label": ["x"]})
    assert bad["ok"] is False and bad["error_kind"] == "bad_input"
    bad = fn(action="status", params={"bogus": "secret"})
    assert bad["ok"] is False and "secret" not in bad["error"]
    with pytest.raises(ValueError):
        focus_tool("frobnicate", {"home": str(tmp_path)})
    monkeypatch.delenv("NM_HOME", raising=False)
    monkeypatch.delenv("NOMORALS_HOME", raising=False)
    with pytest.raises(ValueError):
        focus_tool("status", {})
    # CLI delegates to the same query, legacy JSON/exit kept.
    from nomorals.cmdline.commands.focus import _cmd_focus

    def ns(action, rest, as_json=False):
        return SimpleNamespace(focus_action=action, focus_rest=rest,
                               json=as_json)

    assert _cmd_focus(ns("status", []), _ctx(tmp_path)) == 0
    assert _cmd_focus(ns("pause", [], True), _ctx(tmp_path)) == 0
    assert _cmd_focus(ns("resume", []), _ctx(tmp_path)) == 0
    assert _cmd_focus(ns("sessions", []), _ctx(tmp_path)) == 0
    assert _cmd_focus(ns("pause", ["extra"]), _ctx(tmp_path)) == 2
    assert _cmd_focus(ns("stop", ["done"]), _ctx(tmp_path)) == 0
    assert _cmd_focus(ns("today", [], True), _ctx(tmp_path)) == 0
    assert _cmd_focus(ns("frobnicate", []), _ctx(tmp_path)) == 2
    # Chat plain words delegate too; frames/buttons shapes kept,
    # extra words refuse instead of being ignored.
    svc = FocusService(home=tmp_path)
    out = handle_focus_command("start Deep work", svc)
    assert "𝗙𝗢𝗖𝗨𝗦" in out and "`/focus pause`" in out
    assert "Usage" in handle_focus_command("pause extra", svc)
    assert "Interruption logged" in handle_focus_command(
        "interrupt doorbell", svc)
    assert "Stopped" in handle_focus_command("stop", svc)
    assert "today:" in handle_focus_command("today", svc)
    assert "focus sessions" in handle_focus_command("sessions", svc)
    # Runtime chat surface keeps its buttons and home seam.
    from nomorals.agents.partner.runtime_reach import (
        RuntimeReachMixin)

    class Host(RuntimeReachMixin):
        pass

    host = Host()
    host.context = SimpleNamespace(
        settings=SimpleNamespace(home_path=tmp_path), db=None)
    out = host._control_focus("status")
    text = out.text if hasattr(out, "text") else str(out)
    assert "no focus session running" in text
    out = host._control_focus("start Phone focus")
    text = out.text if hasattr(out, "text") else str(out)
    assert "focus started (Phone focus)" in text
