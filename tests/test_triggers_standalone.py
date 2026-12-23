"""Triggers standalone surfaces: chat /trigger, brain tool, caps,
/watch revival (matcher + schedule handler), failures readers,
template secret generation, entity feeders, routines mirror shapes.

All offline: fake context/engine/scheduler, injected search_fn.
"""

from __future__ import annotations

import asyncio
import os
from types import SimpleNamespace

import pytest

from nomorals.storage.db import Database
from nomorals.triggers import config as tcfg
from nomorals.triggers import failures as tf
from nomorals.triggers import saved_search as ss
from nomorals.triggers.chat import control_trigger
from nomorals.triggers.engine import ENGINE_KEY, TriggerEngine, attach
from nomorals.triggers.tools import register as register_trigger_tool
from nomorals.triggers.tools import trigger_dispatch


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    for var in list(os.environ):
        if var.startswith("NM_TRIGGER_"):
            monkeypatch.delenv(var, raising=False)
    tf.clear_failures()
    yield
    tf.clear_failures()


def _context(**engine_kw):
    sent = []
    engine_kw.setdefault(
        "notify_fn", lambda trig, title, body, eng: {"ok": True})
    engine_kw.setdefault(
        "send_message", lambda chat, text: sent.append((chat, text)))
    context = SimpleNamespace(db=Database(":memory:"), extras={})
    engine = TriggerEngine(context.db, context, **engine_kw)
    attach(engine, context)
    return context, engine, sent


def _text(reply) -> str:
    return reply.text if hasattr(reply, "text") else str(reply)


def _buttons(reply):
    return getattr(reply, "buttons", []) or []


# ── chat /trigger ────────────────────────────────────────────────────

def test_chat_help_copyable_commands_and_home():
    context, _engine, _sent = _context()
    reply = control_trigger("help", context=context)
    text = _text(reply)
    assert "`/trigger list`" in text
    assert "`/trigger add price BTC below 60000`" in text
    flat = [b for row in _buttons(reply) for b in row]
    assert ("🏠 Home", "menu") in flat
    assert any(cmd == "trigger list" for _label, cmd in flat)


def test_chat_verbs_end_to_end():
    context, engine, _sent = _context()
    reply = control_trigger("add price BTC below 60000", context=context)
    assert "created" in _text(reply)
    triggers = engine.list()
    assert len(triggers) == 1
    tid = triggers[0].id

    reply = control_trigger("list", context=context)
    assert tid in _text(reply)
    assert f"`/trigger show {tid}`" in _text(reply)
    flat = [b for row in _buttons(reply) for b in row]
    assert any(cmd.startswith("trigger show ") for _l, cmd in flat)
    assert ("🏠 Home", "menu") in flat

    # prefix resolution (buttons carry short ids)
    reply = control_trigger(f"show {tid[:16]}", context=context)
    assert "Price alert" in _text(reply)
    assert f"`/trigger run {tid}`" in _text(reply)

    reply = control_trigger(f"run {tid}", context=context)
    assert "✅" in _text(reply)

    reply = control_trigger(f"disable {tid}", context=context)
    assert "disabled" in _text(reply)
    reply = control_trigger(f"run {tid}", context=context)
    assert "disabled" in _text(reply)  # honest, with enable command
    assert f"`/trigger enable {tid}`" in _text(reply)

    reply = control_trigger(f"enable {tid}", context=context)
    assert "enabled" in _text(reply)

    reply = control_trigger(f"history {tid}", context=context)
    assert "fired" in _text(reply)

    reply = control_trigger("status", context=context)
    assert "1 trigger(s), 1 enabled" in _text(reply)
    assert "caps" in _text(reply)

    reply = control_trigger("templates", context=context)
    assert "price_alert" in _text(reply)
    assert "`/trigger templates webhook_relay`" in _text(reply)

    reply = control_trigger(f"remove {tid}", context=context)
    assert "removed" in _text(reply)
    assert engine.list() == []


def test_chat_add_simple_forms_and_template_webhook_secret():
    context, engine, _sent = _context()
    reply = control_trigger("add daily 07:00 Morning briefing",
                            context=context)
    assert "created" in _text(reply)
    reply = control_trigger("add url https://example.com/page",
                            context=context)
    assert "created" in _text(reply)
    reply = control_trigger("add bus mission.*", context=context)
    assert "created" in _text(reply)

    reply = control_trigger("add webhook", context=context,
                            chat="telegram:1")
    text = _text(reply)
    assert "webhook secret (shown once)" in text
    hook = [t for t in engine.list() if t.source == "webhook"][0]
    assert hook.condition.get("secret")  # never defaults open
    assert hook.condition["secret"] in text  # shown once to owner
    # ...but masked on show/list surfaces
    shown = _text(control_trigger(f"show {hook.id}", context=context))
    assert hook.condition["secret"] not in shown
    assert "********" in shown


def test_chat_unknown_and_missing_are_honest():
    context, _engine, _sent = _context()
    assert "unknown /trigger verb" in _text(
        control_trigger("frobnicate", context=context))
    assert "no trigger" in _text(
        control_trigger("show nope", context=context))
    assert "unavailable" in _text(control_trigger("list", context=None))


def test_resolve_engine_fresh_binds_sender():
    sent = []
    context = SimpleNamespace(
        db=Database(":memory:"),
        extras={"trigger_send_message":
                lambda chat, text: sent.append((chat, text))})
    reply = control_trigger(
        "add template webhook_relay chat=telegram:9", context=context)
    assert "created" in _text(reply)
    engine = context.extras[ENGINE_KEY]
    hook = engine.list()[0]
    result = engine.manual_fire(hook.id)
    assert result["fired"] is True
    assert sent and sent[0][0] == "telegram:9"


# ── brain tool ───────────────────────────────────────────────────────

class _FakeRegistry:
    def __init__(self, context):
        self.context = context
        self.tools = {}

    def register(self, name, *, description, capability,
                 result_protocol=None, parameters=None):
        def deco(fn):
            self.tools[name] = {
                "fn": fn, "description": description,
                "capability": capability,
                "result_protocol": result_protocol,
                "parameters": parameters}
            return fn
        return deco


def test_brain_tool_register_and_dispatch():
    from nomorals.core.policy import Capability

    context, engine, _sent = _context()
    registry = _FakeRegistry(context)
    register_trigger_tool(registry)
    assert "trigger" in registry.tools
    spec = registry.tools["trigger"]
    assert spec["capability"] is Capability.DB_WRITE
    assert spec["result_protocol"] == "dict_ok"
    tool = spec["fn"]

    out = tool("create", template="price_alert",
               params={"symbol": "ETH", "direction": "above",
                       "value": 4000})
    assert out["ok"] is True
    tid = out["trigger"]["id"]

    out = tool("list")
    assert out["ok"] and len(out["triggers"]) == 1
    out = tool("show", id=tid[:16])
    assert out["ok"] and out["trigger"]["id"] == tid
    out = tool("run", id=tid)
    assert out["ok"] is True and out["outcome"] == "fired"
    out = tool("history", id=tid)
    assert out["ok"] and out["history"]
    out = tool("templates")
    assert any(t["name"] == "webhook_relay" for t in out["templates"])
    out = tool("status")
    assert out["ok"] and out["total"] == 1 and "caps" in out
    out = tool("disable", id=tid)
    assert out["trigger"]["enabled"] is False
    out = tool("enable", id=tid)
    assert out["trigger"]["enabled"] is True
    out = tool("remove", id=tid)
    assert out["ok"] is True
    out = tool("bogus")
    assert out["ok"] is False


def test_brain_tool_webhook_secret_generated_and_masked():
    context, _engine, _sent = _context()
    out = trigger_dispatch(context, "create", template="webhook_relay",
                           params={"chat": "telegram:1"})
    assert out["ok"] is True
    assert out["generated_secret"]
    assert out["trigger"]["condition"]["secret"] == "********"
    listed = trigger_dispatch(context, "list")
    assert out["generated_secret"] not in str(listed)

    out = trigger_dispatch(context, "create", template="webhook_relay",
                           params={"chat": "telegram:1",
                                   "allow_open": True})
    assert out["ok"] is True and "warning" in out
    assert "generated_secret" not in out


# ── failures readers ─────────────────────────────────────────────────

def test_failures_readable_via_chat_tool_and_engine():
    def boom(trig, title, body, eng):
        raise RuntimeError("notify exploded")

    context, engine, _sent = _context(notify_fn=boom)
    t = engine.add("x", "bus", {"topic": "a.*"}, "notify", {})
    result = engine.manual_fire(t.id)
    assert result["outcome"] == "error"

    rows = engine.failures()
    assert rows and "engine.action.notify" in rows[0]["site"]

    text = _text(control_trigger("failures", context=context))
    assert "notify exploded" in text

    out = trigger_dispatch(context, "failures")
    assert out["ok"] and out["total"] >= 1
    assert "notify exploded" in out["failures"][0]["message"]


# ── caps configurable, unlimited default ─────────────────────────────

def test_caps_defaults_and_env_override(monkeypatch, tmp_path):
    assert tcfg.url_max_bytes() == 0       # unlimited default
    assert tcfg.file_hash_max_bytes() == 0
    assert tcfg.history_ttl_s() == 0       # keep forever
    assert tcfg.bus_max_depth() == 8       # safety valve, env-removable
    monkeypatch.setenv("NM_TRIGGER_URL_MAX_BYTES", "1234")
    monkeypatch.setenv("NM_TRIGGER_BUS_MAX_DEPTH", "0")
    monkeypatch.setenv("NM_TRIGGER_HISTORY_RETENTION_DAYS", "7")
    assert tcfg.url_max_bytes() == 1234
    assert tcfg.bus_max_depth() == 0
    assert tcfg.history_ttl_s() == 7 * 86400

    # file hash: capped vs whole-file digests differ past the cap
    from nomorals.triggers.sources import _sha256_file

    path = tmp_path / "big.bin"
    path.write_bytes(b"a" * 100 + b"b" * 100)
    assert _sha256_file(path, max_bytes=100) != _sha256_file(path)
    monkeypatch.setenv("NM_TRIGGER_FILE_HASH_MAX_BYTES", "100")
    assert _sha256_file(path) == _sha256_file(path, max_bytes=100)


def test_history_retention_unlimited_default(monkeypatch):
    _context_obj, engine, _sent = _context()
    t = engine.add("x", "bus", {"topic": "a.*"}, "notify", {})
    engine.manual_fire(t.id)
    assert engine.store.purge_old() == 0          # default: keep
    assert engine.history(t.id)
    monkeypatch.setenv("NM_TRIGGER_HISTORY_RETENTION_DAYS", "0.0000001")
    import time as _time; _time.sleep(0.05)
    removed = engine.store.purge_old(wait=True)
    assert removed >= 1


def test_failure_ledger_cap_env(monkeypatch):
    monkeypatch.setenv("NM_TRIGGER_FAILURE_LEDGER_MAX", "3")
    for i in range(5):
        tf.record_failure(f"site{i}", ValueError("x"))
    assert len(tf.recent_failures(0)) == 3
    monkeypatch.setenv("NM_TRIGGER_FAILURE_LEDGER_MAX", "0")
    tf.record_failure("site5", ValueError("x"))
    tf.record_failure("site6", ValueError("x"))
    assert len(tf.recent_failures(0)) == 5  # unlimited now


def test_digest_floor_env(monkeypatch):
    from nomorals.triggers import validate_definition

    with pytest.raises(Exception):
        validate_definition("webhook", {}, "notify",
                            {"digest": True, "digest_every_s": 5})
    monkeypatch.setenv("NM_TRIGGER_DIGEST_MIN_EVERY_S", "0")
    _cond, params, _cd = validate_definition(
        "webhook", {}, "notify", {"digest": True, "digest_every_s": 5})
    assert params["digest_every_s"] == 5.0


# ── /watch revival ───────────────────────────────────────────────────

class _FakeScheduler:
    """Canonical scheduler shape: records add() one-shot tool jobs."""

    def __init__(self):
        self.jobs = []

    def list_jobs(self):
        return list(self.jobs)

    def add(self, name, spec, kind, payload, **kwargs):
        job = {"id": f"job-{len(self.jobs)}", "name": name,
               "spec": spec, "kind": kind, "payload": payload}
        self.jobs.append(job)
        return job

    def remove(self, job_id):
        self.jobs = [j for j in self.jobs if j["id"] != job_id]
        return True


def test_watch_matcher_and_schedule_handler_fires_alert(tmp_path):
    store = ss.SavedSearchStore(db_path=str(tmp_path / "watch.db"))
    alerts = []
    context = SimpleNamespace(db=Database(":memory:"), extras={})
    scheduler = _FakeScheduler()

    def fake_search(query, limit):
        assert "property" in query
        return [{"title": "2-bed flat in Yaba ₦1.4m/year",
                 "snippet": "2 bedroom apartment Yaba ₦1,400,000",
                 "provenance": {"url": "https://example.com/listing1"}}]

    status = ss.register_saved_search(
        scheduler, store, alerts.append, context=context,
        search_fn=fake_search)
    assert status["handler"] is True
    assert status["scheduled"] is True
    assert scheduler.jobs[0]["payload"]["tool"] == \
        ss.SAVED_SEARCH_TICK_TOOL
    # idempotent re-register: no duplicate cron job
    ss.register_saved_search(scheduler, store, alerts.append,
                             context=context, search_fn=fake_search)
    assert len(scheduler.jobs) == 1

    reply = ss.control_watch("2bed Yaba under 1.5m", context=context)
    assert "watching" in reply

    # The tick tool's sweep, exercised directly.
    out = {"matches": len(ss.check_all(store, sender=alerts.append))}
    assert out["matches"] == 1
    assert alerts and "New match" in alerts[0]
    assert "example.com/listing1" in alerts[0]

    # dedup: same listing never alerts twice (cadence forced due)
    watch = store.list()[0]
    store._db.execute("UPDATE saved_searches SET last_run = 0")
    store._db.commit()
    out = {"matches": len(ss.check_all(store, sender=alerts.append))}
    assert out["matches"] == 0
    assert len(alerts) == 1
    assert watch.id


def test_watch_honest_warning_without_backend(tmp_path, monkeypatch):
    store = ss.SavedSearchStore(db_path=str(tmp_path / "watch.db"))
    context = SimpleNamespace(
        db=Database(":memory:"),
        extras={"saved_search_store": store})
    monkeypatch.setattr(ss, "matcher_status", lambda domain=None: {
        "property": {"matcher": "web-search", "ready": False,
                     "detail": "no web-search backend configured"}})
    reply = ss.control_watch("2bed Yaba under 1.5m", context=context)
    # Created but loudly flagged — never a silent decoy; it activates
    # when a backend is configured.
    assert "watching" in reply
    assert "NOT alerting yet" in reply
    assert len(store.list()) == 1


def test_watch_exact_ttl_forever_and_cadence(tmp_path):
    store = ss.SavedSearchStore(db_path=str(tmp_path / "watch.db"))
    spec = ss.parse_watch("gig python dev forever every 30m")
    assert spec["ttl_days"] == 0 and spec["cadence"] == "30m"
    w = store.create(spec["domain"], spec["query"], spec["filters"],
                     cadence=spec["cadence"], ttl_days=spec["ttl_days"],
                     exact_ttl=True)
    assert w.expires_at == 0 and w.cadence_s == 1800
    assert store.purge_expired() == 0  # never-expire survives purge
    assert "never expires" in ss.format_search(w)

    spec = ss.parse_watch("2bed Yaba for 30 days")
    w2 = store.create(spec["domain"], spec["query"], spec["filters"],
                      ttl_days=spec["ttl_days"], exact_ttl=True)
    assert w2.ttl_days == 30


def test_watch_brain_tool_register(tmp_path):
    store = ss.SavedSearchStore(db_path=str(tmp_path / "watch.db"))
    context = SimpleNamespace(
        db=Database(":memory:"), extras={"saved_search_store": store})
    registry = _FakeRegistry(context)
    ss.register(registry)  # old version could never register
    assert "saved_watch" in registry.tools
    tool = registry.tools["saved_watch"]["fn"]
    assert tool("list")["ok"] is True
    assert tool("status")["ok"] is True


def test_ensure_schedule_uses_real_scheduler_api():
    scheduler = _FakeScheduler()
    assert ss.ensure_schedule(scheduler) is True
    assert ss.ensure_schedule(scheduler) is True  # idempotent
    assert len(scheduler.jobs) == 1
    assert ss.ensure_schedule(object()) is False  # never raises


# ── entity feeders ───────────────────────────────────────────────────

def test_entity_feeders_honest_noop(monkeypatch):
    from nomorals.triggers.entity_feed import attach_entity_feeders

    for var in ("NM_HOME_ASSISTANT_URL", "NM_HOME_ASSISTANT_TOKEN",
                "NM_HA_URL", "NM_HA_TOKEN", "NM_MQTT_HOST",
                "NM_MQTT_ENABLED"):
        monkeypatch.delenv(var, raising=False)
    context, engine, _sent = _context()
    status = attach_entity_feeders(engine, context)
    assert status["ha"]["started"] is False
    assert "not configured" in status["ha"]["skipped"]
    assert status["mqtt"]["started"] is False
    assert "not configured" in status["mqtt"]["skipped"]


def test_entity_feeders_construct_when_configured(monkeypatch):
    import nomorals.integrations.mqtt_client as mqtt_mod
    import nomorals.integrations.smarthome_integration as ha_mod
    from nomorals.triggers.entity_feed import attach_entity_feeders

    built = {}

    class FakeBridge:
        def __init__(self, host, port, **kw):
            built["mqtt"] = (host, port, kw)

        def start(self):
            built["mqtt_started"] = True

    class FakeStream:
        def __init__(self, url, token, **kw):
            built["ha"] = (url, token, kw)

        async def start(self):
            built["ha_started"] = True

    monkeypatch.setattr(mqtt_mod, "MQTTBridge", FakeBridge)
    monkeypatch.setattr(ha_mod, "HAWebSocket", FakeStream)
    monkeypatch.setenv("NM_MQTT_HOST", "broker.local")
    monkeypatch.setenv("NM_HOME_ASSISTANT_URL",
                       "http://homeassistant.local:8123")
    monkeypatch.setenv("NM_HOME_ASSISTANT_TOKEN", "tok")
    context, engine, _sent = _context()

    async def _attach():
        return attach_entity_feeders(engine, context)

    status = asyncio.run(_attach())
    assert status["mqtt"]["started"] is True
    assert built["mqtt"][0] == "broker.local"
    assert built["mqtt"][2]["trigger_engine"] is engine
    assert status["ha"]["started"] is True
    assert built["ha"][0].endswith("/api/websocket")
    assert built["ha"][2]["trigger_engine"] is engine


# ── routines mirror shapes ───────────────────────────────────────────

def test_routines_register_local_shapes():
    from nomorals.integrations.routines import (
        Routine,
        RoutineStarter,
        register_local,
    )

    _context_obj, engine, _sent = _context()
    routine = Routine(id="r1", name="morning",
                      starter=RoutineStarter(kind="time", at="07:00",
                                             days="weekdays"),
                      conditions=[], actions=[])
    trigger = register_local(engine, routine)
    assert trigger is not None
    assert trigger.source == "schedule"
    assert trigger.action_params["title"].startswith("Routine fired")

    routine = Routine(id="r2", name="garage",
                      starter=RoutineStarter(kind="device",
                                             entity_id="cover.garage",
                                             to_state="open"), conditions=[], actions=[])
    trigger = register_local(engine, routine)
    assert trigger is not None
    assert trigger.condition == {"entity_id": "cover.garage",
                                 "to": "open"}

    routine = Routine(id="r3", name="sunrise",
                      starter=RoutineStarter(kind="sun", event="sunrise"),
                      conditions=[], actions=[])
    trigger = register_local(engine, routine)
    assert trigger is not None
    assert trigger.condition["entity_id"] == "sun.sun"
