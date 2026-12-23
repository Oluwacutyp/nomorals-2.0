"""Worker E infra proofs: ACP parallel lanes, brain snapshot gate,
CLI lazy boot.

* ACP ``call_many`` was serial by default (and the traced view
  forwarded ``max_workers=1`` into even the native registry): now
  parallel on the shared priority lanes, per-server MCP FIFO,
  order preserved, failure isolated, explicit ``1`` = exact serial.
* ``PartnerBrain.generate_with_tools`` handed raw context/history
  straight to the loop, bypassing the scope-filtered snapshot the
  main path uses: now tagged records + history origins filter
  through the same snapshot; owner DM keeps everything.
* CLI boot imported ~180 command modules for every invocation:
  handlers resolve lazily, settings-only commands never boot
  context, identity of re-exported handlers is preserved.
"""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest


# ── ACP call_many ─────────────────────────────────────────────────────

class _FakeManager:
    """Two MCP servers; each call sleeps, records overlap per server."""

    def __init__(self, delay=0.25):
        self.delay = delay
        self.lock = threading.Lock()
        self.active = {}
        self.max_active = {}
        self.order = []

    def servers(self):
        return [SimpleNamespace(name="alpha"),
                SimpleNamespace(name="beta")]

    def list_tools(self, server):
        return [{"name": "slow", "description": "slow",
                 "inputSchema": {}}]

    def call_tool(self, server, tool, arguments):
        with self.lock:
            self.active[server] = self.active.get(server, 0) + 1
            self.max_active[server] = max(
                self.max_active.get(server, 0), self.active[server])
            self.order.append((server, arguments.get("n")))
        time.sleep(self.delay)
        with self.lock:
            self.active[server] -= 1
        if arguments.get("fail"):
            return {"isError": True,
                    "content": [{"type": "text", "text": "boom"}]}
        return {"content": [{"type": "text",
                             "text": f"{server}:{arguments.get('n')}"}]}


def _view(manager, shared=None):
    from nomorals.api.acp import _SessionRegistryView
    from nomorals.core.policy import CapabilitySet

    session = SimpleNamespace(id="s1")
    return _SessionRegistryView(shared, session, manager,
                                CapabilitySet.all())


def test_acp_call_many_parallel_across_servers_fifo_within():
    manager = _FakeManager(delay=0.25)
    view = _view(manager)
    view.call_many([("mcp_alpha_slow", {"n": 0})], actor="warmup")
    manager.order.clear()
    calls = [("mcp_alpha_slow", {"n": 1}), ("mcp_beta_slow", {"n": 2}),
             ("mcp_alpha_slow", {"n": 3}), ("mcp_beta_slow", {"n": 4})]
    started = time.perf_counter()
    outcomes = view.call_many(calls, actor="acp:test")
    elapsed = time.perf_counter() - started
    # Serial would be 4 x 0.25 = 1.0s; two servers in parallel with
    # per-server FIFO = 2 rounds = ~0.5s.
    assert elapsed < 0.85, elapsed
    assert [o.value["text"] for o in outcomes] == [
        "alpha:1", "beta:2", "alpha:3", "beta:4"]
    # One connection per server: never overlapped itself.
    assert manager.max_active == {"alpha": 1, "beta": 1}
    # Per-server FIFO order preserved.
    assert [n for s, n in manager.order if s == "alpha"] == [1, 3]
    assert [n for s, n in manager.order if s == "beta"] == [2, 4]


def test_acp_call_many_explicit_serial_and_failure_isolation():
    manager = _FakeManager(delay=0.05)
    view = _view(manager)
    started = time.perf_counter()
    outcomes = view.call_many(
        [("mcp_alpha_slow", {"n": 1}), ("mcp_beta_slow", {"n": 2})],
        max_workers=1, actor="acp:test")
    assert time.perf_counter() - started >= 0.09  # exact serial
    assert all(o.ok for o in outcomes)
    # A failing MCP call is an Err in place; siblings still land.
    outcomes = view.call_many(
        [("mcp_alpha_slow", {"n": 1, "fail": True}),
         ("mcp_beta_slow", {"n": 2})], actor="acp:test")
    assert not outcomes[0].ok and "boom" in str(outcomes[0].error)
    assert outcomes[1].ok and outcomes[1].value["text"] == "beta:2"


def test_acp_call_many_native_delegates_parallel_not_serial():
    """Native calls go through the shared registry's parallel
    call_many with the batch width — never max_workers=1."""
    from nomorals.core.result import Ok

    seen = {}

    class _Shared:
        def get(self, name):
            return None if name.startswith("mcp_") else object()

        def call_many(self, calls, max_workers=None, actor=None,
                      capabilities=None, owner=False):
            seen["max_workers"] = max_workers
            seen["calls"] = calls
            return [Ok(name) for name, _ in calls]

    manager = _FakeManager(delay=0.01)
    view = _view(manager, shared=_Shared())
    outcomes = view.call_many(
        [("ping", {}), ("mcp_alpha_slow", {"n": 7}), ("pong", {})],
        actor="owner", owner=True)
    assert seen["max_workers"] not in (None, 1)
    assert [name for name, _ in seen["calls"]] == ["ping", "pong"]
    assert outcomes[0].value == "ping"
    assert outcomes[1].value["text"] == "alpha:7"
    assert outcomes[2].value == "pong"


def test_acp_traced_call_many_defaults_parallel_and_traces():
    from nomorals.api.acp import _TracedRegistryView
    from nomorals.core.result import Ok

    seen = {}

    class _Shared:
        def call_many(self, calls, max_workers=None, **common):
            seen["max_workers"] = max_workers
            return [Ok(1), Ok(2)]

    emitted = []
    session = SimpleNamespace(
        id="s1", cancel_event=threading.Event())
    view = _TracedRegistryView(_Shared(), session, emitted.append)
    outcomes = view.call_many([("a", {}), ("b", {})])
    assert seen["max_workers"] is None  # profile width, not serial
    assert [o.value for o in outcomes] == [1, 2]
    kinds = [e["params"]["update"]["sessionUpdate"] for e in emitted]
    assert kinds == ["tool_call", "tool_call",
                     "tool_call_update", "tool_call_update"]


# ── brain snapshot gate ───────────────────────────────────────────────

class _RecordingLoop:
    def __init__(self):
        self.seen = None

    def run(self, goal, *, context_lines=(), history=(), actor=None,
            capabilities=None, loop_ctx=None, route=None):
        self.seen = {"goal": goal, "lines": list(context_lines),
                     "history": list(history), "loop_ctx": loop_ctx}
        return SimpleNamespace(ok=True, answer="done")


def _brain():
    from nomorals.agents.partner.brain import PartnerBrain
    from nomorals.core.config import Settings
    from nomorals.core.policy import CapabilitySet

    settings = Settings()
    settings.partner.general_agent_nl = False
    ctx = SimpleNamespace(
        settings=settings, capabilities=CapabilitySet.all(),
        db=None, extras={})
    brain = object.__new__(PartnerBrain)
    brain.context = ctx
    brain.settings = settings
    brain._tool_loop_inst = _RecordingLoop()
    return brain


def _msg(platform, chat_id, kind, *, meta=None):
    from nomorals.social.chat.base import ChatMessage, ChatRef

    return ChatMessage(
        chat=ChatRef(platform=platform, chat_id=chat_id, kind=kind),
        incoming=True, text="hello", sender_id="someone",
        meta=meta or {})


_RECORDS = [
    {"text": "OWN-GROUP-LINE", "chat_key": "telegram:-100",
     "owner_private": False},
    {"text": "OTHER-GROUP-SECRET", "chat_key": "telegram:-200",
     "owner_private": False},
    {"text": "OWNER-PRIVATE-SECRET", "chat_key": "",
     "owner_private": True},
]


def test_generate_with_tools_group_cannot_leak_tagged_context():
    from nomorals.llm.base import Message
    from nomorals.social.chat.base import ChatKind

    brain = _brain()
    own_hist = Message.user("own history")
    own_hist._origin_chat_key = "telegram:-100"
    foreign_hist = Message.user("foreign history")
    foreign_hist._origin_chat_key = "telegram:-200"
    msg = _msg("telegram", "-100", ChatKind.GROUP)
    brain.generate_with_tools(
        msg, is_owner=True,  # owner speaking IN a group: still scoped
        context_records=_RECORDS,
        context_lines=[{"text": "DICT-OTHER-SECRET",
                        "chat_key": "whatsapp:9@g.us",
                        "owner_private": False},
                       "caller-composed own-room line"],
        history=[own_hist, foreign_hist])
    lines = brain._tool_loop_inst.seen["lines"]
    joined = "\n".join(lines)
    assert "OWN-GROUP-LINE" in joined
    assert "caller-composed own-room line" in joined
    assert "OTHER-GROUP-SECRET" not in joined
    assert "OWNER-PRIVATE-SECRET" not in joined
    assert "DICT-OTHER-SECRET" not in joined
    hist = brain._tool_loop_inst.seen["history"]
    assert [h.content for h in hist] == ["own history"]
    assert msg.meta["context_scope"]["restricted"] is True


def test_generate_with_tools_owner_dm_keeps_everything():
    from nomorals.social.chat.base import ChatKind

    brain = _brain()
    msg = _msg("telegram", "42", ChatKind.DM)
    brain.generate_with_tools(msg, is_owner=True,
                              context_records=_RECORDS)
    joined = "\n".join(brain._tool_loop_inst.seen["lines"])
    assert "OWN-GROUP-LINE" in joined
    assert "OTHER-GROUP-SECRET" in joined
    assert "OWNER-PRIVATE-SECRET" in joined
    assert msg.meta["context_scope"]["allow_owner_private"] is True


def test_generate_with_tools_owner_override_in_group():
    from nomorals.social.chat.base import ChatKind

    brain = _brain()
    msg = _msg("telegram", "-100", ChatKind.GROUP,
               meta={"owner_context_override": True})
    brain.generate_with_tools(msg, is_owner=True,
                              context_records=_RECORDS)
    joined = "\n".join(brain._tool_loop_inst.seen["lines"])
    assert "OWNER-PRIVATE-SECRET" in joined  # sovereignty, explicit


def test_generate_with_tools_stranger_dm_scoped():
    from nomorals.social.chat.base import ChatKind

    brain = _brain()
    msg = _msg("telegram", "777", ChatKind.DM)
    brain.generate_with_tools(msg, is_owner=False,
                              context_records=_RECORDS)
    joined = "\n".join(brain._tool_loop_inst.seen["lines"])
    assert "OWNER-PRIVATE-SECRET" not in joined
    assert "OTHER-GROUP-SECRET" not in joined


# ── CLI lazy boot ─────────────────────────────────────────────────────

def test_cli_boot_imports_no_command_modules():
    import subprocess
    import sys

    code = (
        "import sys, nomorals.cli\n"
        "mods=[m for m in sys.modules "
        "if m.startswith('nomorals.cmdline.commands.')]\n"
        "assert not mods, mods\n"
        "from nomorals.cmdline import dispatch\n"
        "assert len(dispatch._COMMANDS) > 200\n"
        "assert not [m for m in sys.modules "
        "if m.startswith('nomorals.cmdline.commands.')]\n"
        "h=dispatch._COMMANDS['doctor'].handler\n"
        "assert 'nomorals.cmdline.commands.doctor' in sys.modules\n"
        "from nomorals.cli import _cmd_doctor\n"
        "assert _cmd_doctor is h\n"
        "print('lazy-ok')\n")
    out = subprocess.run([sys.executable, "-c", code],
                         capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    assert "lazy-ok" in out.stdout


def test_cli_settings_only_never_builds_context(monkeypatch):
    from nomorals.cmdline import dispatch

    def _boom(settings):  # pragma: no cover - must not be called
        raise AssertionError("build_context called for settings-only")

    import nomorals.agents.context as ctx_mod
    monkeypatch.setattr(ctx_mod, "build_context", _boom)
    out = dispatch.run_command_string("config")
    assert "exit code" not in out
    assert out  # rendered config


def test_cli_unknown_command_suggests_without_boot():
    from nomorals.cmdline.dispatch import _suggest_command

    assert "status" in _suggest_command("statuss")
