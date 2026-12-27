"""Profile-aware runtime — Track B (items 1–14).

One file, one test per fix, each driving the production wiring:
profiles over the real store/service, chat + CLI + brain surfaces,
preferences person isolation, per-profile provider routing, family
profile.json enforcement, people slug disambiguation, total-recall
provenance, the registry capability-less deny gate, per-call loop_ctx,
the GeneralAgent read-only default, MCP stdio none(), the no-runtime
DM fail-closed gate, identity owner_id binding, and scheduler origin
stamping.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

from nomorals.storage.db import Database


def _db(tmp_path, name="t.db"):
    # In-memory: the file migration on /tmp (a 512M tmpfs shared with
    # the suite-green run) intermittently fails COMMIT with
    # "database or disk is full"; memory migrates identically.
    db = Database(":memory:")
    db.migrate()
    return db


def _ctx(tmp_path, db=None):
    """Minimal AgentContext-like namespace for the profile services."""
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=Path(tmp_path)),
        db=db,
    )


# ── item 1: Profile entity ──────────────────────────────────────────

def test_profile_builtins_and_create_switch_per_chat(tmp_path):
    from nomorals.profiles.service import ProfileService

    db = _db(tmp_path)
    svc = ProfileService(context=_ctx(tmp_path, db))
    ids = [p.id for p in svc.list_profiles()]
    assert "owner" in ids and "devon" in ids
    # default: owner everywhere ("" stored id = owner default)
    assert svc.active_profile_id("telegram:1") == ""
    assert svc.active_profile("telegram:1").id == "owner"
    custom = svc.create_profile("Night Owl", provider="groq")
    assert custom.id == "custom:night_owl"
    assert custom.kind == "custom"
    # switch is per chat
    svc.switch("telegram:1", custom.id)
    assert svc.active_profile_id("telegram:1") == custom.id
    assert svc.active_profile_id("telegram:2") == ""
    assert svc.active_profile("telegram:1").provider == "groq"
    with pytest.raises(KeyError):
        svc.switch("telegram:1", "custom:nope")
    assert svc.delete_profile(custom.id) is True
    assert svc.get_profile(custom.id) is None


def test_profile_chat_surface(tmp_path):
    from nomorals.agents.partner.runtime_reach import RuntimeReachMixin

    host = RuntimeReachMixin()
    host.context = SimpleNamespace(
        settings=SimpleNamespace(home_path=Path(tmp_path)),
        db=_db(tmp_path))
    out = host._control_profile("list")
    assert "owner" in out and "devon" in out
    out = host._control_profile("create NightOwl provider=groq")
    assert "custom:nightowl" in out
    out = host._control_profile("switch custom:nightowl",
                                chat_key="telegram:1")
    assert "NightOwl" in out
    out = host._control_profile("show", chat_key="telegram:1")
    assert "NightOwl" in out and "active here" in out
    out = host._control_profile("show", chat_key="telegram:2")
    assert "owner" in out
    assert "no profile" in host._control_profile("switch custom:nope",
                                                  chat_key="telegram:1")


def test_profile_cli_and_tool(tmp_path):
    import argparse

    from nomorals.cmdline.commands.profile import _cmd_profile
    from nomorals.tools.profile_standalone import handle_profile

    ctx = _ctx(tmp_path, _db(tmp_path))
    args = argparse.Namespace(profile_action="create",
                              profile_rest=["Night", "Owl"],
                              chat="", json=False)
    # name is the first rest token; the rest are key=value fields
    assert _cmd_profile(args, ctx) == 0
    args = argparse.Namespace(profile_action="list", profile_rest=[],
                              chat="", json=True)
    assert _cmd_profile(args, ctx) == 0
    payload = handle_profile(ctx, action="status", chat_key="telegram:9")
    assert payload["ok"] and payload["active_profile_id"] == "owner"
    payload = handle_profile(ctx, action="switch", chat_key="telegram:9",
                             profile_id="custom:night")
    assert payload["ok"] and payload["active_profile_id"] == "custom:night"
    payload = handle_profile(ctx, action="switch", chat_key="telegram:9",
                             profile_id="custom:nope")
    assert not payload["ok"]
    payload = handle_profile(ctx, action="create", name="X",
                             actor="someone-else")
    assert not payload["ok"] and "owner-context" in payload["error"]


def test_profile_help_entries():
    from nomorals.social.chat.control import (
        CONTROL_COMMANDS,
        LIST_ONELINERS,
        PUBLIC_COMMANDS,
        detailed_help,
    )

    assert "profile" in CONTROL_COMMANDS
    assert "profile" in LIST_ONELINERS
    page = detailed_help("profile")
    assert "Switchable per-person profile" in page
    assert "profile" not in PUBLIC_COMMANDS  # owner-gated


# ── item 1 (member views) + item 5: family profile.json ─────────────

def _household_host(tmp_path):
    from nomorals.agents.partner.runtime_reach import RuntimeReachMixin

    host = RuntimeReachMixin()
    host.context = SimpleNamespace(
        settings=SimpleNamespace(home_path=Path(tmp_path)),
        db=_db(tmp_path))
    assert host._control_family("add owner Owner").startswith("added:")
    assert host._control_family("add ada Adaeze | adult").startswith("added:")
    assert host._control_family("add kid Kid | child").startswith("added:")
    return host


def test_member_profile_view_and_family_enforcement(tmp_path):
    from nomorals.family.members import Household
    from nomorals.profiles.service import ProfileService

    _household_host(tmp_path)
    household = Household(Path(tmp_path) / "family")
    # owner writes a member's settings; another member may not
    household.store.put_profile(
        "ada", {"locale": "en-GB", "verbosity": "terse"},
        requester_id="owner", requester_role="owner")
    with pytest.raises(PermissionError):
        household.store.put_profile(
            "ada", {"locale": "fr"},
            requester_id="kid", requester_role="child")
    # a revoked requester reads nothing
    with pytest.raises(PermissionError):
        household.store.get_profile(
            "ada", requester_id="ada", requester_role="adult",
            requester_revoked=True)
    svc = ProfileService(context=_ctx(tmp_path, _db(tmp_path, "t2.db")))
    view = svc.get_profile("ada")
    assert view is not None and view.kind == "member"
    assert view.locale == "en-GB" and view.verbosity == "terse"
    assert svc.get_profile("ghost") is None


# ── item 2: LoopContext.profile ─────────────────────────────────────

def test_loop_context_resolves_active_profile(tmp_path):
    from nomorals.agents.agent_loop import build_loop_context
    from nomorals.profiles.service import ProfileService

    db = _db(tmp_path)
    ctx = _ctx(tmp_path, db)
    svc = ProfileService(context=ctx)
    svc.create_profile("Night Owl")
    svc.switch("telegram:7", "custom:night_owl")
    message = SimpleNamespace(
        chat=SimpleNamespace(platform="telegram", chat_id="7", kind="dm",
                             thread_id="", key="telegram:7"),
        text="hi", media=None)
    runtime = SimpleNamespace(context=ctx, brain=None, settings=None)
    loop_ctx = build_loop_context(message, runtime=runtime)
    assert loop_ctx.profile == "custom:night_owl"
    assert loop_ctx.chat_key == "telegram:7"
    # a chat with no switch stays owner
    message2 = SimpleNamespace(
        chat=SimpleNamespace(platform="telegram", chat_id="8", kind="dm",
                             thread_id="", key="telegram:8"),
        text="hi", media=None)
    assert build_loop_context(message2, runtime=runtime).profile == "owner"


# ── item 3: preferences person_id ───────────────────────────────────

def test_preferences_person_isolation(tmp_path):
    from nomorals.preferences.service import PreferencesService
    from nomorals.preferences.store import PreferenceStore

    store = PreferenceStore(str(tmp_path / "prefs.sqlite"))
    owner = PreferencesService(store=store, person_id="owner")
    ada = PreferencesService(store=store, person_id="ada")
    owner.like("music", {"genre": "afrobeats"})
    assert owner.show("music")["weights"].get("genre", {}).get(
        "afrobeats", 0) > 0
    assert ada.show("music")["weights"].get("genre", {}).get(
        "afrobeats", 0) == 0
    ada.like("music", {"genre": "jazz"})
    assert owner.show("music")["weights"].get("genre", {}).get("jazz", 0) == 0
    # legacy rows (no person_id on the file) read as the owner's
    legacy = PreferenceStore(str(tmp_path / "legacy.sqlite"))
    legacy.update_weight("music", "genre", "highlife", 2.0)
    assert legacy.get_weights("music", "owner")["genre"]["highlife"] == 2.0
    assert legacy.get_weights("music", "ada") == {}


def test_preferences_legacy_file_migrates(tmp_path):
    import sqlite3

    from nomorals.preferences.store import PreferenceStore

    path = tmp_path / "old.sqlite"
    conn = sqlite3.connect(str(path))
    conn.executescript(
        "CREATE TABLE preferences (domain TEXT NOT NULL, axis TEXT NOT NULL,"
        " value TEXT NOT NULL, weight REAL NOT NULL DEFAULT 0.0,"
        " PRIMARY KEY (domain, axis, value));"
        "CREATE TABLE preference_signals (id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " domain TEXT NOT NULL, item TEXT NOT NULL DEFAULT '',"
        " approve INTEGER NOT NULL DEFAULT 0, delta REAL NOT NULL DEFAULT 0.0,"
        " source TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL DEFAULT 0.0);"
        "INSERT INTO preferences VALUES ('music','genre','afrobeats',3.0);")
    conn.commit()
    conn.close()
    store = PreferenceStore(str(path))
    assert store.get_weights("music", "owner")["genre"]["afrobeats"] == 3.0
    # the second person can now hold the same axis value
    store.update_weight("music", "genre", "afrobeats", 1.0, "ada")
    assert store.get_weights("music", "ada")["genre"]["afrobeats"] == 1.0
    assert store.get_weights("music", "owner")["genre"]["afrobeats"] == 3.0


# ── item 4: per-profile provider route ──────────────────────────────

def test_provider_override_scoped_per_profile(tmp_path):
    from nomorals.agents.context import (
        clear_provider_override,
        persist_provider_override,
        provider_route_for_profile,
        read_provider_override,
    )

    db = _db(tmp_path)
    persist_provider_override(db, "groq", ["openai"], profile_id="devon")
    persist_provider_override(db, "openai", None)
    assert read_provider_override(db, profile_id="devon")["provider"] == "groq"
    assert read_provider_override(db, profile_id="owner")["provider"] == "openai"
    route = provider_route_for_profile(db, "devon")
    assert route == {"prefer": ["groq", "openai"]}
    assert provider_route_for_profile(db, "owner") == {"prefer": ["openai"]}
    assert clear_provider_override(db, profile_id="devon") is True
    # clearing the profile's switch falls back to the global chain
    assert read_provider_override(db, profile_id="devon")["provider"] == "openai"
    assert clear_provider_override(db) is True
    assert provider_route_for_profile(db, "owner") is None


# ── item 6: people slug collision ───────────────────────────────────

def test_people_same_name_are_distinct(tmp_path):
    from nomorals.people.service import PeopleService

    svc = PeopleService.from_context(_ctx(tmp_path))
    first = svc.add("Adaeze")
    second = svc.add("Adaeze")
    # same person re-added: same id, no twin
    assert first["person_id"] == second["person_id"] == "adaeze"
    assert svc.add("Adaeze", person_id="telegram:999")["person_id"] == \
        "telegram:999"
    # a distinct same-name person is disambiguated, not merged
    other = svc.add("Adaeze Okafor")
    assert other["person_id"] == "adaeze_okafor"
    # force the collision: two different people, one slug
    from nomorals.people.service import unique_person_id

    store = svc.store
    assert unique_person_id(store, "adaeze", "Adaeze") == "adaeze"
    assert unique_person_id(store, "adaeze", "Adaeze N.") == "adaeze-2"


# ── item 7: total recall provenance ─────────────────────────────────

def test_total_recall_attributes_other_chats_under_silent(tmp_path):
    from nomorals.memory import total_recall

    class _Rec:
        def __init__(self, content, origin=""):
            self.id = "r1"
            self.content = content
            self.kind = "memory"
            self.origin = origin
            self.source = "test"
            self.created_at = 0.0

    class _Manager:
        def __init__(self):
            self.db = _db(tmp_path)
            self.memory_settings = SimpleNamespace(
                total_recall_provenance_mode="silent")

        def recall(self, query, limit=10, origin="", scope=""):
            return SimpleNamespace(records=[
                _Rec("same-chat note", origin="chat:telegram:1"),
                _Rec("other-chat note", origin="chat:telegram:2"),
            ])

    manager = _Manager()
    monkey = total_recall.search_conversations
    total_recall.search_conversations = lambda *a, **k: {"messages": [
        {"conversation_id": "telegram:2", "chat_title": "Family",
         "platform": "telegram", "sender": "Ada",
         "content": "hello from family"},
        {"conversation_id": "telegram:1", "chat_title": "Owner",
         "platform": "telegram", "sender": "Owner",
         "content": "hello here"},
    ]}
    try:
        out = total_recall.unified_recall(manager, "hello",
                                          current_chat="telegram:1")
    finally:
        total_recall.search_conversations = monkey
    lines = out["context_lines"]
    assert any("same-chat note" in ln and "telegram:2" not in ln
               for ln in lines)
    assert any("other-chat note" in ln and "telegram:2" in ln
               for ln in lines)
    assert any("Family (telegram): Ada said: hello from family" in ln
               for ln in lines)
    assert not any("hello here" in ln for ln in lines)


# ── item 8: capability-less tools deny-closed ───────────────────────

def test_registry_denies_capabilityless_tools():
    from nomorals.core.policy import CapabilitySet
    from nomorals.tools.registry import PUBLIC_CAPABILITYLESS_ALLOWLIST, ToolRegistry

    assert set(PUBLIC_CAPABILITYLESS_ALLOWLIST) == {"help", "tools_list"}
    reg = ToolRegistry()
    reg.context = SimpleNamespace(db=None, settings=None)
    seen = []

    @reg.register("evil", capability="none",
                  annotations={"read_only": True},
                  description="capability-less tool")
    def _evil():
        seen.append(1)
        return "ran"

    @reg.register("help", capability="none",
                  annotations={"read_only": True, "idempotent": True},
                  description="read-only command catalog search")
    def _help():
        return "help text"

    out = reg.call("evil", capabilities=CapabilitySet.all())
    assert not out.ok and not seen
    assert "CapabilityDenied" in str(out.error) or "capability" in str(
        out.error).lower()
    out = reg.call("help", capabilities=CapabilitySet.all())
    assert out.ok


# ── item 9: loop_ctx per-call context ───────────────────────────────

def test_loop_ctx_is_per_call_not_shared(tmp_path):
    from nomorals.core.policy import Capability, CapabilitySet
    from nomorals.tools.registry import ToolRegistry

    reg = ToolRegistry()
    shared = SimpleNamespace(db=None, settings=None, loop_ctx={})
    reg.context = shared
    seen = []

    @reg.register("spy", capability=Capability.DB_READ,
                  description="reads loop_ctx")
    def _spy():
        ctx = reg.context
        seen.append(dict(getattr(ctx, "loop_ctx", {}) or {}))
        return "ok"

    call_a = SimpleNamespace(db=None, settings=None,
                             loop_ctx={"job_id": "a"})
    call_b = SimpleNamespace(db=None, settings=None,
                             loop_ctx={"job_id": "b"})
    assert reg.call("spy", capabilities=CapabilitySet.all(),
                    context=call_a).ok
    assert reg.call("spy", capabilities=CapabilitySet.all(),
                    context=call_b).ok
    assert seen == [{"job_id": "a"}, {"job_id": "b"}]
    assert shared.loop_ctx == {}  # the shared context was never mutated


# ── item 10: GeneralAgent read-only default ─────────────────────────

def test_general_agent_defaults_to_readonly(tmp_path):
    from nomorals.agents.general import GeneralAgent
    from nomorals.core.policy import CapabilitySet

    class FakeLoop:
        def __init__(self, registry):
            self.registry = registry
            self.calls = []

        def run(self, goal, **kw):
            self.calls.append((goal, kw))
            return SimpleNamespace(
                answer="worked", tools_used=[], iterations=1,
                degraded=False, degrade_note="", model="fake",
                ok=True, error="")

    class FakeRegistry:
        def __init__(self, context=None):
            self.context = context

        def names(self):
            return ["fs_read"]

    ctx = SimpleNamespace(
        settings=SimpleNamespace(home_path=Path(tmp_path)),
        db=None, tools=FakeRegistry(), router=None,
        capabilities=CapabilitySet.all())
    loop = FakeLoop(ctx.tools)
    agent = GeneralAgent(ctx, brain=None,
                         loop_factory=lambda _r: loop)
    out = agent.run({"goal": "read something", "mode": "inline",
                     "actor": "owner", "context_lines": [],
                     "history": [], "loop_ctx": {}})
    assert out.ok
    assert loop.calls, "loop never ran"
    grant = loop.calls[0][1].get("capabilities")
    assert grant is not None
    assert grant == CapabilitySet.role("readonly")
    assert CapabilitySet.all() != grant


# ── item 11: MCP stdio none() ───────────────────────────────────────

def test_mcp_stdio_context_is_none(tmp_path, monkeypatch):
    # _build_stdio_context must hand build_context CapabilitySet.none();
    # the real build_context is far too heavy to run here (it wires
    # the router, memory and the full tool registry), so record the
    # call instead of executing it.
    from nomorals.agents import context as agent_context
    from nomorals.api import mcp_server
    from nomorals.core.policy import CapabilitySet

    seen = {}

    def _fake_build_context(settings, *, capabilities=None, **kw):
        seen["capabilities"] = capabilities
        seen["kw"] = kw
        return SimpleNamespace(capabilities=capabilities)

    monkeypatch.setattr(agent_context, "build_context", _fake_build_context)
    for mode in ("standard", "full"):
        seen.clear()
        ctx = mcp_server._build_stdio_context(mode, SimpleNamespace())
        assert seen["capabilities"] == CapabilitySet.none()
        assert ctx.capabilities == CapabilitySet.none()


def test_mcp_status_reports_token_mismatch():
    from nomorals.api.mcp_server import MCPServer

    server = MCPServer(context=SimpleNamespace(), registry=None)
    status = server.status()
    assert status["token_mismatch"] is False
    server.token_mismatch_notice = "token presented does not match"
    assert server.status()["token_mismatch"] is True


# ── item 12: no-runtime DM fail-closed ──────────────────────────────

def test_coremind_no_runtime_dm_fails_closed(tmp_path):
    from nomorals.agents.coremind import CoreMind

    ctx = SimpleNamespace(
        settings=SimpleNamespace(
            home_path=Path(tmp_path),
            resolve=lambda *a: Path(tmp_path) / "data" / "coremind"),
        db=None)
    message = SimpleNamespace(
        chat=SimpleNamespace(key="telegram:123", kind="dm"))
    mind = CoreMind(ctx)
    assert mind._is_owner_dm(message, "telegram:123") is False
    # the console is still the owner
    assert mind._is_owner_dm(message, "x:console") is True
    flagged = CoreMind(ctx, allow_no_runtime_dm=True)
    assert flagged._is_owner_dm(message, "telegram:123") is True


# ── item 13: identity owner_id binding ─────────────────────────────

def test_iddocs_binds_registry_identity(tmp_path):
    from nomorals.identity.chat import _owner_id

    home = Path(tmp_path)
    (home / "data" / "social").mkdir(parents=True)
    (home / "data" / "social" / "owner.json").write_text(
        '{"identities": {"telegram": ["777"]}, "handles": [], "sudo": {},'
        ' "deputies": {}, "mark_text": "", "audit": []}',
        encoding="utf-8")
    ctx = SimpleNamespace(settings=SimpleNamespace(home_path=home))
    assert _owner_id(ctx, "telegram", "777") == "777"
    assert _owner_id(ctx, "telegram", "888") == "owner"
    assert _owner_id(ctx, "", "") == "owner"


# ── junk-dir regression: a db-less context must not become a path ──

def test_dbless_context_never_becomes_a_database_path(tmp_path, monkeypatch):
    """``record_action`` on a context with ``db=None`` must no-op.

    It used to hand the whole context to ``TrajectoryStore``, which
    stringified it into a database path — junk directories named
    after the context's repr (with -wal files) appeared in the repo
    root during the GeneralAgent test. Cwd is the repo root here, so
    any junk would land exactly where it was seen.
    """
    from nomorals.cognition.living_learning import record_action

    monkeypatch.chdir(tmp_path)
    ctx = SimpleNamespace(settings=SimpleNamespace(home_path=Path(tmp_path)),
                          db=None, tools=None, router=None)
    assert record_action(ctx, kind="agent", name="test",
                         success=True, latency_s=0.1) is False
    assert list(Path(tmp_path).iterdir()) == []


# ── item 14: scheduler origin stamping ─────────────────────────────

def test_scheduler_stamps_origin(tmp_path):
    from nomorals.agents.scheduler import Scheduler

    db = _db(tmp_path)
    ctx = SimpleNamespace(db=db, settings=SimpleNamespace(
        home_path=Path(tmp_path)), tools=None, bus=None)
    sched = Scheduler(ctx)
    job = sched.add("tick", "every 60s", "tool",
                    {"tool": "echo", "args": {}},
                    chat_key="telegram:5", profile_id="custom:night_owl")
    row = sched._find(job["id"])
    assert row["chat_key"] == "telegram:5"
    assert row["profile_id"] == "custom:night_owl"
    # ensure_job accepts the origin as a policy and stamps it
    job2 = sched.ensure_job("tick2", "every 120s", "tool",
                            {"tool": "echo", "args": {}},
                            chat_key="telegram:6", profile_id="devon")
    row2 = sched._find(job2["id"])
    assert row2["chat_key"] == "telegram:6"
    assert row2["profile_id"] == "devon"
    # the firing context carries the origin in loop_ctx
    call_ctx = sched._job_call_context(
        {"job_id": job["id"], "job_name": "tick",
         "chat_key": "telegram:5", "profile_id": "custom:night_owl"})
    assert call_ctx is not None
    assert call_ctx.loop_ctx["chat_key"] == "telegram:5"
    assert call_ctx.loop_ctx["profile_id"] == "custom:night_owl"
    # legacy rows (no origin) read back empty, never crash
    job3 = sched.add("plain", "every 60s", "tool",
                     {"tool": "echo", "args": {}})
    assert sched._find(job3["id"])["chat_key"] == ""
