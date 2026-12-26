"""Wave 221: webgame parity composition."""
from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.tools.webgames import (
    WEBGAME_QUERY_ACTIONS, format_webgame_query, register,
    run_webgame, webgame_is_write, webgame_query)
from nomorals.webgames import handle_game
from nomorals.webgames.department import runner_status, validate_config
from nomorals.webgames.life_sim import gift, resolve_target
from nomorals.webgames.runner import RunConfig, Runner, get_runner


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def test_catalogue_status_reads_paged_create_nothing(
        tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    out = webgame_query("actions", context=ctx, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(WEBGAME_QUERY_ACTIONS) == 12
    assert out["has_more"]
    names = []
    for offset in range(0, 12, 5):
        page = webgame_query("actions", context=ctx,
                             limit=5, offset=offset)
        names += [r["name"] for r in page["catalogue"]]
    assert names == list(WEBGAME_QUERY_ACTIONS)
    assert webgame_is_write("start")
    assert webgame_is_write("target")
    assert not webgame_is_write("status")
    assert not webgame_is_write(42)
    status = webgame_query("status", context=ctx)
    assert status["ok"] and status["running"] is False
    assert "idle · target @death4all" in status["reply"]
    counters = webgame_query("counters", context=ctx, limit=2)
    assert counters["total"] == 6 and counters["count"] == 2
    assert counters["has_more"]
    rest = webgame_query("counters", context=ctx, limit=2, offset=2)
    assert rest["counters"][0]["name"] != counters["counters"][0]["name"]
    target = webgame_query("target", context=ctx)
    assert target["ok"] and target["target"] == "death4all"
    assert target["reply"] == "target is death4all"
    # Reads created nothing.
    assert list(tmp_path.iterdir()) == []
    # Home: explicit > context > NM_HOME > ~/.nomorals; a blank
    # NM_HOME is no home at all, never the cwd.
    explicit = tmp_path / "explicit"
    from_env = tmp_path / "env"
    monkeypatch.setenv("NM_HOME", str(from_env))
    out = webgame_query("home", context=ctx, home=str(explicit))
    assert out["home"] == str(explicit)
    out = webgame_query("home", context=ctx)
    assert out["home"] == str(tmp_path)
    out = webgame_query("home")
    assert out["home"] == str(from_env)
    monkeypatch.setenv("NM_HOME", "   ")
    out = webgame_query("home")
    assert out["home"] == os.path.expanduser("~/.nomorals")


def test_validation_before_anything_touched(tmp_path):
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
        dict(action="status", value="secret"),
        dict(action="start", value="now"),
        dict(action="target", value=42),
        dict(action="target", value=["a", "b"]),
        dict(action="target", value="@"),
        dict(action="target", value="@@someone"),
        dict(action="target", value="has space"),
        dict(action="target", value="../secret"),
        dict(action="amount", value=0),
        dict(action="amount", value="0"),
        dict(action="amount", value=-5),
        dict(action="amount", value="false"),
        dict(action="amount", value=True),
        dict(action="amount", value=1.5),
        dict(action="slots", value=0),
        dict(action="slots", value="two"),
        dict(action="maxslots", value=-1),
        dict(action="cap", value=-1),
        dict(action="cap", value=""),
        dict(action="status", home=""),
        dict(action="status", home=42),
    ]
    for kwargs in bad:
        out = webgame_query(context=ctx, **kwargs)
        assert out["ok"] is False, kwargs
        assert out["error_kind"] == "bad_input", kwargs
        assert "secret" not in out["error"], kwargs
    assert list(tmp_path.iterdir()) == []


def test_setters_persist_clamp_and_zero_is_real(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    out = webgame_query("target", context=ctx, value="@someone")
    assert out["ok"] and out["reply"] == "target set to @someone"
    state = tmp_path / "data" / "webgames" / "state.json"
    assert state.is_file()
    assert str(tmp_path) not in json.dumps(
        {k: v for k, v in out.items() if k != "status"})
    out = webgame_query("amount", context=ctx, value="2,500,000")
    assert out["amount"] == 2_500_000
    assert "amount set to 2,500,000" in out["reply"]
    # Ceiling clamps slots and says so; 0 removes it for real.
    webgame_query("maxslots", context=ctx, value=3)
    out = webgame_query("slots", context=ctx, value=12)
    assert out["slots"] == 3 and out["clamped"] is True
    assert "slots set to 3 (ceiling" in out["reply"]
    out = webgame_query("maxslots", context=ctx, value=0)
    assert out["max_slots"] == 0
    assert "unlimited" in out["reply"]
    # An explicit maxslots 0 is never overridden by the setting.
    monkeypatch.setenv("NM_WEBGAMES_MAX_SLOTS", "5")
    assert RunConfig(max_slots=0).max_slots == 0
    assert RunConfig().max_slots == 5
    monkeypatch.delenv("NM_WEBGAMES_MAX_SLOTS")
    out = webgame_query("slots", context=ctx, value=12)
    assert out["slots"] == 12 and out["clamped"] is False
    out = webgame_query("cap", context=ctx, value=500)
    assert out["daily_cap"] == 500
    out = webgame_query("cap", context=ctx, value=0)
    assert out["daily_cap"] == 0 and "unlimited" in out["reply"]
    # A fresh runner over the same home sees the durable config
    # (the old brain/CLI setters were memory-only).
    reloaded = Runner(tmp_path)
    assert reloaded.config.target == "someone"
    assert reloaded.config.amount == 2_500_000
    assert reloaded.config.slots == 12
    # Same home, different spelling: one runner, split counters
    # never minted.
    assert get_runner(tmp_path) is get_runner(
        tmp_path / "data" / "..")
    # Start/stop through the query with a fake cycle.
    runner = get_runner(tmp_path)
    runner._cycle = lambda index: None
    started = webgame_query("start", context=ctx)
    assert started["ok"] and started["started"]
    again = webgame_query("start", context=ctx)
    assert again["already"] is True
    assert "already running" in again["reply"]
    stopped = webgame_query("stop", context=ctx)
    assert stopped["ok"] and stopped["stopped"]
    assert format_webgame_query(stopped) == stopped["reply"]


def test_corrupt_state_quarantine_symlink_and_rollback(
        tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    root = tmp_path / "data" / "webgames"
    root.mkdir(parents=True)
    state = root / "state.json"
    state.write_text("{not json", encoding="utf-8")
    status = webgame_query("status", context=ctx)
    assert status["ok"] and status["state_corrupt"] is True
    assert "damaged" in status["reply"]
    # The damaged bytes are quarantined by name on save, never
    # silently emptied/overwritten.
    out = webgame_query("target", context=ctx, value="someone")
    assert out["ok"] and out["was_corrupt"] is True
    assert (root / "state.json.corrupt").read_text(
        encoding="utf-8") == "{not json"
    assert Runner(tmp_path).config.target == "someone"
    # Garbage-typed rows are corrupt too, never laundered.
    state.write_text(json.dumps({
        "config": {"target": "x", "amount": "false",
                   "headless": "false"},
        "stats": {"gifted": True}}), encoding="utf-8")
    fresh_home = tmp_path / "fresh"
    (fresh_home / "data" / "webgames").mkdir(parents=True)
    (fresh_home / "data" / "webgames" / "state.json").write_text(
        state.read_text(encoding="utf-8"), encoding="utf-8")
    status = webgame_query("status", context=_ctx(fresh_home))
    assert status["state_corrupt"] is True
    assert status["gifted"] == 0
    # A symlinked state path is refused and its target untouched.
    elsewhere = tmp_path / "elsewhere.json"
    elsewhere.write_text('{"config": {}, "stats": {}}',
                         encoding="utf-8")
    link_home = tmp_path / "linked"
    (link_home / "data" / "webgames").mkdir(parents=True)
    (link_home / "data" / "webgames" / "state.json").symlink_to(
        elsewhere)
    refused = webgame_query("status", context=_ctx(link_home))
    assert refused["error_kind"] == "refused"
    assert "symlink" in refused["error"]
    assert elsewhere.read_text(encoding="utf-8") == (
        '{"config": {}, "stats": {}}')
    # A failed persist rolls the whole configure back.
    runner = Runner(tmp_path / "rollback")
    before = runner.config.to_dict()

    def boom(self):
        raise OSError("disk full")

    monkeypatch.setattr(Runner, "_persist_state", boom)
    with pytest.raises(OSError):
        runner.configure(target="someone", amount=123)
    assert runner.config.to_dict() == before
    out = webgame_query("amount", context=_ctx(tmp_path / "rollback"),
                        value=123)
    assert out["error_kind"] == "unavailable"


def test_organ_garbage_types_strict(tmp_path, monkeypatch):
    for kwargs in (
            dict(target=42), dict(target=""), dict(target="@@x"),
            dict(amount=0), dict(amount="false"), dict(amount=True),
            dict(amount=1.5), dict(slots=0), dict(daily_cap=-1),
            dict(max_slots=-1), dict(headless="false"),
            dict(keep_profiles=1), dict(delay=(5.0, 2.0)),
            dict(delay="fast"), dict(delay=(0.0, float("inf")))):
        with pytest.raises(ValueError):
            RunConfig(**kwargs)
    with pytest.raises(ValueError):
        RunConfig.from_dict({"bogus": 1})
    with pytest.raises(ValueError):
        RunConfig.from_dict("abc")
    monkeypatch.setenv("NM_WEBGAMES_MAX_SLOTS", "lots")
    with pytest.raises(ValueError):
        RunConfig()
    monkeypatch.setenv("NM_WEBGAMES_MAX_SLOTS", "-2")
    with pytest.raises(ValueError):
        RunConfig()
    monkeypatch.delenv("NM_WEBGAMES_MAX_SLOTS")
    runner = Runner(tmp_path)
    with pytest.raises(ValueError):
        runner.configure(amount=0)
    with pytest.raises(ValueError):
        runner.configure(bogus=1)
    with pytest.raises(ValueError):
        runner.stop(timeout="soon")
    with pytest.raises(ValueError):
        get_runner("")
    with pytest.raises(ValueError):
        get_runner(tmp_path, config={"target": "x"})
    # Department validation names garbage instead of crashing.
    bad = SimpleNamespace(target=42, amount="false", slots=True,
                          max_slots=-1, daily_cap="x",
                          headless="false", keep_profiles=1)
    report = validate_config(bad)
    assert report["ok"] is False and len(report["problems"]) >= 5
    assert runner_status("")["error_kind"] == "bad_input"
    assert runner_status(tmp_path)["ok"] is True
    # Life Sim seams: no float/bool/string amount laundering, no
    # garbage handle reaching the network.
    account = SimpleNamespace()
    assert gift(account, "id", amount=1.5)["ok"] is False
    assert gift(account, "id", amount=True)["ok"] is False
    assert gift(account, 42, amount=10)["ok"] is False
    assert resolve_target(42) is None
    assert resolve_target("") is None


def test_endpoint_get_reads_post_writes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    svc = DevonEndpoints.__new__(DevonEndpoints)

    def call(command, src):
        request = SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=src if command == "GET" else {},
            json=lambda: src)
        return svc.h_devon_webgame(request)

    status, _, body = call("GET", {"action": "actions",
                                   "limit": "2", "offset": "2"})
    assert status == 200
    payload = json.loads(body)
    assert payload["count"] == 2 and payload["total"] == 12
    status, _, body = call("GET", {"action": "target"})
    assert json.loads(body)["target"] == "death4all"
    assert list(tmp_path.iterdir()) == []
    status, _, body = call(
        "POST", {"action": "target", "value": "@someone"})
    assert status == 200
    assert json.loads(body)["target"] == "someone"
    status, _, body = call("GET", {"action": "status"})
    assert json.loads(body)["target"] == "someone"
    status, _, body = call(
        "POST", {"action": "cap", "value": 0})
    assert status == 200
    assert json.loads(body)["daily_cap"] == 0
    for command, src, want in (
            ("GET", {"action": "target", "value": "secret"}, 400),
            ("GET", {"action": "start"}, 400),
            ("GET", {"action": "stop"}, 400),
            ("GET", {"action": "provision"}, 400),
            ("GET", {"action": "actions", "limit": "0"}, 400),
            ("GET", {"action": "actions", "limit": "abc"}, 400),
            ("POST", {"action": "cap", "value": -1}, 400),
            ("POST", {"action": "amount", "value": "false"}, 400),
            ("POST", {"action": "amount", "value": ["1"]}, 400),
            ("POST", {"action": "status", "bogus": 1}, 400),
            ("POST", {"action": 42}, 400)):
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
    _, fn = captured["webgame"]
    status = fn(action="status")
    assert status["running"] is False and "idle" in status["reply"]
    assert fn(action="slots", value="4")["slots"] == 4
    assert fn(action="maxslots", value="0")["max_slots"] == 0
    assert fn(action="target")["target"] == "death4all"
    assert fn(action="amount", value="0")["error"] == (
        "amount needs a number")
    unknown = fn(action="frobnicate")
    assert "unknown webgame action" in unknown["error"]
    assert "usage" in unknown
    # Brain setters persist now (they were memory-only).
    fn(action="target", value="@someone")
    assert Runner(tmp_path).config.target == "someone"
    assert run_webgame(_ctx(tmp_path), action="counters")["total"] == 6
    # CLI delegates to the same query, legacy JSON/exit kept.
    from nomorals.cmdline.commands.webgame import _cmd_webgame
    from nomorals.cmdline.parser import _parser

    args = _parser().parse_args(["webgame", "status"])
    assert _cmd_webgame(args, _ctx(tmp_path)) == 0
    args = _parser().parse_args(["webgame", "slots", "9"])
    assert _cmd_webgame(args, _ctx(tmp_path)) == 0
    assert Runner(tmp_path).config.slots == 9
    args = _parser().parse_args(
        ["webgame", "counters", "--limit", "2", "--json"])
    assert _cmd_webgame(args, _ctx(tmp_path)) == 0
    garbage = SimpleNamespace(
        webgame_action="cap", value="-1", json=False,
        webgame_limit=None, webgame_offset=None)
    assert _cmd_webgame(garbage, _ctx(tmp_path)) == 2
    # Chat plain words delegate too; extra words refuse, a
    # negative cap never becomes unlimited.
    ctx = SimpleNamespace(home=str(tmp_path))
    assert "idle" in handle_game("status", ctx)
    assert handle_game("target @", ctx) == "target needs a handle"
    assert "2,500,000" in handle_game("amount 2,500,000", ctx)
    assert "cap needs a number" in handle_game("cap -5", ctx)
    assert "usage:" in handle_game("status extra", ctx)
    assert "usage:" in handle_game("target a b", ctx)
    assert "/webgame" in handle_game("frobnicate", ctx)
    assert "counters" in handle_game("counters", ctx)
    # Runtime chat surface keeps its buttons and home seam.
    from nomorals.agents.partner.runtime_system import (
        RuntimeSystemMixin)

    class Host(RuntimeSystemMixin):
        pass

    host = Host()
    host.context = SimpleNamespace(db=None)
    host.settings = SimpleNamespace(home_path=tmp_path)
    out = host._control_webgame("status")
    text = out.text if hasattr(out, "text") else str(out)
    assert "idle" in text and "@someone" in text
