"""Claim #16 priority 1 — digest audience seam canary.

The leak: a public group ``/search`` digest rebuilt the chat from
its key (group laundered to DM kind), hardcoded ``is_owner=True``,
and ran the tool loop with owner capabilities and unscoped memory
tools — DM-private memory could land in the room. These tests pin
the three layers: real message threaded into the digest, owner
capabilities require a private audience, and memory tools enforce
``context_scope`` at execution. Offline, fake brain/manager only.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

from nomorals.agents.partner import brain_dispatch as bd
from nomorals.social.chat.base import ChatKind, ChatMessage, ChatRef

CANARY = "CANARY-DM-ONLY-FACT-7f3a"
REPLY = ("Handler output with enough unique words to digest: "
         "alpha bravo charlie delta echo foxtrot golf hotel india.")


class FakeBrain:
    def __init__(self, answer="digested answer in own words"):
        self.answer = answer
        self.calls = []

    def generate_with_tools(self, message, *, context_lines=(),
                            is_owner=False, restricted_grant="outsider",
                            **kw):
        self.calls.append({
            "message": message, "is_owner": is_owner,
            "restricted_grant": restricted_grant,
            "context_lines": list(context_lines)})
        return SimpleNamespace(answer=self.answer)


def _msg(kind, chat_id="-100", sender_id="owner-1", meta=None):
    return ChatMessage(
        chat=ChatRef(platform="telegram", chat_id=chat_id, kind=kind),
        incoming=True, text="/search steering words",
        sender_id=sender_id, message_id="m-1", meta=meta or {})


def _apply(message, *, is_owner):
    brain = FakeBrain()
    runtime = SimpleNamespace(brain=brain)
    with patch.object(bd, "digest_applies", lambda *a, **k: True), \
            patch.object(bd, "brain_gate_mode", lambda *a, **k: "enforce"), \
            patch.object(bd, "brain_available", lambda *a, **k: True):
        out, attempted = bd.apply_brain_pass(
            "search", runtime, object(), REPLY,
            message=message, question="/search steering",
            is_owner=is_owner)
    assert attempted and out
    return brain.calls[0]


# ── layer 1: real message threaded, no reconstruction ────────────

def test_group_owner_digest_is_public_audience():
    call = _apply(
        _msg(ChatKind.GROUP,
             meta={"owner_context_override": True}),
        is_owner=True)
    msg = call["message"]
    assert msg.chat.kind == ChatKind.GROUP
    assert msg.sender_id == "owner-1"
    assert msg.message_id == "m-1"
    assert "owner_context_override" not in msg.meta
    assert call["is_owner"] is False
    assert call["restricted_grant"] == "digest"


def test_owner_dm_digest_keeps_private_audience():
    call = _apply(_msg(ChatKind.DM, chat_id="42"), is_owner=True)
    assert call["message"].chat.kind == ChatKind.DM
    assert call["is_owner"] is True


def test_stranger_dm_digest_restricted():
    call = _apply(_msg(ChatKind.DM, chat_id="777",
                       sender_id="stranger"), is_owner=False)
    assert call["is_owner"] is False


def test_absent_message_digest_fails_closed():
    call = _apply(None, is_owner=True)
    assert call["is_owner"] is False
    assert call["message"].chat.kind == ChatKind.GROUP


def test_digest_passages_group_owner_restricted():
    brain = FakeBrain()
    passage = SimpleNamespace(
        work="W", section="S", snippet="a passage about stillness")
    group = _msg(ChatKind.GROUP)
    out = bd.digest_passages(
        brain, group.chat, question="q?", passages=[passage],
        is_owner=True, message=group)
    assert out
    assert brain.calls[0]["is_owner"] is False
    dm = _msg(ChatKind.DM, chat_id="42")
    bd.digest_passages(
        brain, dm.chat, question="q?", passages=[passage],
        is_owner=True, message=dm)
    assert brain.calls[1]["is_owner"] is True
    # Chat-only legacy call: no message, no owner standing.
    bd.digest_passages(
        brain, dm.chat, question="q?", passages=[passage],
        is_owner=True)
    assert brain.calls[2]["is_owner"] is False


# ── layer 2: capabilities follow audience ────────────────────────

class _RecordingLoop:
    def __init__(self):
        self.seen = None

    def run(self, goal, *, context_lines=(), history=(), actor=None,
            capabilities=None, loop_ctx=None, route=None):
        self.seen = {"actor": actor, "capabilities": capabilities,
                     "loop_ctx": loop_ctx}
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


def test_owner_in_group_gets_outsider_grant():
    from nomorals.core.policy import Capability

    brain = _brain()
    brain.generate_with_tools(_msg(ChatKind.GROUP), is_owner=True)
    seen = brain._tool_loop_inst.seen
    assert seen["actor"] == "outsider"
    assert not seen["capabilities"].grants(Capability.MEM_READ)
    assert not seen["capabilities"].grants(Capability.MEM_WRITE)
    assert not seen["capabilities"].grants(Capability.EXEC_SHELL)
    assert seen["loop_ctx"]["private_audience"] is False
    assert seen["loop_ctx"]["is_owner"] is False
    assert seen["loop_ctx"]["owner_identity"] is True
    assert seen["loop_ctx"]["context_scope"]["allow_cross_chat"] \
        is False


def test_owner_dm_keeps_owner_grant():
    from nomorals.core.policy import Capability

    brain = _brain()
    brain.generate_with_tools(
        _msg(ChatKind.DM, chat_id="42"), is_owner=True)
    seen = brain._tool_loop_inst.seen
    assert seen["actor"] == "owner"
    assert seen["capabilities"].grants(Capability.MEM_READ)
    assert seen["loop_ctx"]["private_audience"] is True


def test_default_is_owner_is_restricted():
    brain = _brain()
    brain.generate_with_tools(_msg(ChatKind.DM, chat_id="42"))
    seen = brain._tool_loop_inst.seen
    assert seen["actor"] == "outsider"
    assert seen["loop_ctx"]["private_audience"] is False


def test_digest_grant_is_model_call_only():
    from nomorals.core.policy import Capability

    brain = _brain()
    brain.generate_with_tools(
        _msg(ChatKind.GROUP), is_owner=True,
        restricted_grant="digest")
    caps = brain._tool_loop_inst.seen["capabilities"]
    assert caps.grants(Capability.MODEL_CALL)
    assert not caps.grants(Capability.FS_READ)
    assert not caps.grants(Capability.SOCIAL_PLAY)
    assert not caps.grants(Capability.MEM_READ)


# ── layer 3: memory tools enforce context_scope ──────────────────

def _record(rid, origin, content):
    return SimpleNamespace(
        id=rid, kind="fact", content=content, score=0.9,
        trust="trusted", source="test", created_at="2026-01-01",
        origin=origin)


class FakeManager:
    def __init__(self):
        self.records = [
            _record("own", "chat:telegram:-100", "own room fact"),
            _record("dm", "chat:telegram:42", CANARY),
            _record("empty", "", "unprovable origin fact"),
            _record("other", "chat:telegram:-200", "other group fact"),
        ]
        self.calls = []

    def recall(self, query, limit=5, kind="", scope=""):
        self.calls.append(("recall", query, limit, scope))
        return SimpleNamespace(records=list(self.records))

    def get(self, rid):
        return next((r for r in self.records if r.id == rid), None)

    def find_one(self, rid):
        return self.get(rid)

    def explain(self, rid, query=""):
        return {"id": rid, "provenance": {"origin": "chat:telegram:42"}}

    def search_conversations(self, query, limit=20, chat_key="",
                             person="", platform="", kind=""):
        self.calls.append(("search", chat_key, person, platform, kind))
        return {"query": query, "count": 2, "messages": [
            {"conversation_id": "telegram:-100",
             "content": "own message", "sender": "ada"},
            {"conversation_id": "telegram:42",
             "content": CANARY, "sender": "owner"},
        ]}

    def unified_recall(self, query, limit=10, current_chat="",
                       person=""):
        self.calls.append(("unified", current_chat, person))
        return {
            "query": query, "cross_chat": True,
            "memories": [
                {"id": "own", "content": "own room fact",
                 "origin": "chat:telegram:-100"},
                {"id": "dm", "content": CANARY,
                 "origin": "chat:telegram:42"},
            ],
            "messages": [
                {"conversation_id": "telegram:-100",
                 "content": "own message", "sender": "ada"},
                {"conversation_id": "telegram:42",
                 "content": CANARY, "sender": "owner"},
            ],
            "context_lines": [f"You remember: {CANARY}"],
        }

    def chat_context(self, chat_key):
        return {"chat_key": chat_key, "recent": []}

    def chats_overview(self):
        return {"chats": [{"chat_key": "telegram:42"}], "count": 1}

    def dashboard(self):
        return {"records": 4}

    def remember(self, *a, **k):
        self.calls.append(("remember",))
        return "new-id"


def _tools(manager, loop_ctx):
    from nomorals.tools.memory import register

    class Reg:
        def __init__(self):
            self.context = SimpleNamespace(
                memory=manager, loop_ctx=loop_ctx)
            self.tools = {}

        def register(self, name, **kw):
            def deco(fn):
                self.tools[name] = fn
                return fn
            return deco

    reg = Reg()
    register(reg)
    return reg.tools


_RESTRICTED = {
    "chat_key": "telegram:-100", "chat_kind": "group",
    "context_scope": {"chat_key": "telegram:-100",
                      "restricted": True,
                      "allow_owner_private": False,
                      "allow_cross_chat": False},
}
_PRIVATE = {
    "chat_key": "telegram:42", "chat_kind": "dm",
    "context_scope": {"chat_key": "telegram:42",
                      "restricted": False,
                      "allow_owner_private": True,
                      "allow_cross_chat": True},
}


def test_restricted_recall_own_origin_only():
    tools = _tools(FakeManager(), _RESTRICTED)
    out = tools["memory_recall"]("fact", scope="chat:telegram:42")
    texts = [m["text"] for m in out["matches"]]
    assert texts == ["own room fact"]
    assert CANARY not in str(out)
    for name in ("memory_timeline", "memory_anticipate"):
        assert CANARY not in str(tools[name]("fact"))


def test_restricted_inspect_and_writes_refused_named():
    manager = FakeManager()
    tools = _tools(manager, _RESTRICTED)
    assert tools["memory_inspect"]("dm")["code"] \
        == "audience_restricted"
    assert tools["memory_inspect"]("own")["ok"] is True
    for call in (
            lambda: tools["memory_remember"](CANARY),
            lambda: tools["memory_forget"]("dm", confirmed=True),
            lambda: tools["memory_update"]("dm", "x"),
            lambda: tools["memory_correct"]("dm", "x"),
            lambda: tools["memory_consolidate"](),
            lambda: tools["memory_restore"]("dm"),
            lambda: tools["memory_tune_weights"](lexical=0.3),
            lambda: tools["memory_rehearse"](),
            lambda: tools["memory_maintain"](),
            lambda: tools["memory_dashboard"](),
            lambda: tools["memory_tombstones"](),
            lambda: tools["memory_weights"](),
    ):
        out = call()
        assert out["ok"] is False
        assert out["code"] == "audience_restricted"
    assert ("remember",) not in manager.calls


def test_restricted_search_and_unified_forced_own_room():
    manager = FakeManager()
    tools = _tools(manager, _RESTRICTED)
    out = tools["memory_search_conversations"](
        "fact", chat_key="telegram:42", person="owner",
        platform="telegram", kind="dm")
    assert ("search", "telegram:-100", "", "", "") in manager.calls
    assert [m["content"] for m in out["messages"]] == ["own message"]
    assert CANARY not in str(out)

    out = tools["memory_unified_recall"](
        "fact", current_chat="telegram:42", person="owner")
    assert ("unified", "telegram:-100", "") in manager.calls
    assert CANARY not in str(out)
    assert out["cross_chat"] is False
    assert out["context_lines"]


def test_restricted_chat_context_own_only():
    tools = _tools(FakeManager(), _RESTRICTED)
    assert tools["memory_chat_context"]()["code"] \
        == "audience_restricted"
    assert tools["memory_chat_context"]("telegram:42")["code"] \
        == "audience_restricted"
    assert tools["memory_chat_context"]("telegram:-100")["ok"]


def test_absent_audience_fails_closed():
    tools = _tools(FakeManager(), {})
    assert tools["memory_recall"]("fact")["matches"] == []
    assert tools["memory_remember"]("x")["code"] \
        == "audience_restricted"
    assert tools["memory_search_conversations"]("fact")["messages"] \
        == []


def test_private_audience_unchanged():
    tools = _tools(FakeManager(), _PRIVATE)
    out = tools["memory_recall"]("fact")
    assert CANARY in str(out)
    assert tools["memory_dashboard"]()["ok"] is True
    assert tools["memory_chat_context"]()["ok"] is True


# ── wisdom sibling ───────────────────────────────────────────────

def test_wisdom_ask_group_owner_digest_restricted():
    from nomorals.agents.partner import runtime_wisdom as rw

    brain = FakeBrain()
    passage = SimpleNamespace(
        work="W", section="S", snippet="a passage about stillness",
        url="", canon_status="canon", slug="", chapter_number=None)
    keeper = SimpleNamespace(
        status=lambda: {"corpus": {"ingested": 2}},
        ask=lambda query, top=5: SimpleNamespace(
            synthesis="stub", passages=[passage]))
    inst = object.__new__(rw.RuntimeWisdomMixin)
    inst.context = object()
    inst.brain = brain
    inst._send_long_checked = lambda platform, chat, text, **kw: text
    with patch.object(bd, "gate_decision",
                      lambda ctx: SimpleNamespace(
                          mode="needs_brain")), \
            patch.object(bd, "brain_available", lambda ctx: True):
        group = _msg(ChatKind.GROUP)
        inst._control_wisdom_ask(
            keeper, "q?", group.chat, is_owner=True, message=group)
        assert brain.calls[0]["is_owner"] is False
        dm = _msg(ChatKind.DM, chat_id="42")
        inst._control_wisdom_ask(
            keeper, "q?", dm.chat, is_owner=True, message=dm)
        assert brain.calls[1]["is_owner"] is True


def test_wisdom_absent_message_no_owner_standing():
    from nomorals.agents.partner import runtime_wisdom as rw

    inst = object.__new__(rw.RuntimeWisdomMixin)
    inst.context = object()
    seen = {}
    inst._control_wisdom_ask = (
        lambda keeper, rest, chat, *, is_owner, message:
        seen.update(is_owner=is_owner, message=message) or "ok")
    inst._ref_from_key = lambda key: ChatRef(
        platform="telegram", chat_id="42", kind=ChatKind.DM)
    with patch.object(rw, "WisdomKeeper", lambda ctx: object()):
        out = inst._control_wisdom(
            "ask what is wisdom?", chat_key="telegram:42",
            message=None)
    assert out == "ok"
    assert seen == {"is_owner": False, "message": None}


def test_restricted_read_shape_named_consistently():
    # Successful restricted reads name own-room-only distinctly
    # from the ok=False audience_restricted refusal.
    tools = _tools(FakeManager(), _RESTRICTED)
    for out in (
            tools["memory_recall"]("fact"),
            tools["memory_search_conversations"]("fact"),
            tools["memory_unified_recall"]("fact")):
        assert out["ok"] is True
        assert out["restricted"] is True
        assert out["audience"] == "own_room_only"
        assert out["code"] == "audience_restricted_own_room_only"
    tools = _tools(FakeManager(), {})
    for out in (
            tools["memory_search_conversations"]("fact"),
            tools["memory_unified_recall"]("fact")):
        assert out["ok"] is True
        assert out["code"] == "audience_restricted_own_room_only"


def test_restricted_recall_fetches_deeper_than_10x():
    # Own-room hit buried past 10x foreign records must surface:
    # fetch deepens instead of starving at the first headroom.
    class BuriedManager(FakeManager):
        def __init__(self):
            super().__init__()
            self.records = [
                _record(f"f{i}", "chat:telegram:42", CANARY)
                for i in range(60)] + [
                _record("own", "chat:telegram:-100", "own room fact")]

        def recall(self, query, limit=5, kind="", scope=""):
            self.calls.append(("recall", query, limit, scope))
            return SimpleNamespace(records=list(self.records[:limit]))

    tools = _tools(BuriedManager(), _RESTRICTED)
    out = tools["memory_recall"]("fact", limit=1)
    assert [m["id"] for m in out["matches"]] == ["own"]
    assert out["restricted_fetch_limit"] == 100
    assert out["restricted_may_be_truncated"] is False


def test_restricted_recall_cap_named_when_truncated():
    # Past the fetch cap, a short own-room set names the limit
    # and possible truncation instead of reading complete.
    class FloodManager(FakeManager):
        def __init__(self):
            super().__init__()
            self.records = [
                _record(f"f{i}", "chat:telegram:42", CANARY)
                for i in range(1500)]

        def recall(self, query, limit=5, kind="", scope=""):
            self.calls.append(("recall", query, limit, scope))
            return SimpleNamespace(records=list(self.records[:limit]))

    tools = _tools(FloodManager(), _RESTRICTED)
    out = tools["memory_recall"]("fact", limit=5)
    assert out["matches"] == []
    assert out["restricted_fetch_limit"] == 1000
    assert out["restricted_may_be_truncated"] is True
