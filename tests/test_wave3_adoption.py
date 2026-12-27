"""Wave-3 adoption: provider gate in router dispatch, outbox lanes
in the gateway send path, context snapshots in brain prompt
assembly, slow-work auto-offload in group turns.

All offline, fake providers/adapters.  Proves with numbers:
provider peak capped at gate width under saturated public groups,
owner-interactive admitted through the reserve while public work
queues, outbox cross-chat parallel vs serial with per-chat FIFO,
zero cross-group / owner-private leakage in assembled snapshot
lines, slow turns ack in order and complete in background while
fast turns are unaffected, profile sizing from the envelope.
"""
from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest

from nomorals.agents.partner.brain import PartnerBrain
from nomorals.agents.partner.group_runtime import (
    GroupTurnRuntime,
    classify_slow_turn,
    group_workers_from_tune,
    snapshot_keep_from_tune,
)
from nomorals.llm.base import Message
from nomorals.llm.providers.mock import MockProvider
from nomorals.llm.router import (
    LLMRouter,
    ProviderConcurrencyGate,
    provider_gate_priority,
    provider_width_from_tune,
)
from nomorals.social.chat.base import (
    ChatAdapter,
    ChatKind,
    ChatMessage,
    ChatRef,
    SendResult,
)
from nomorals.social.chat.gateway import ChatGateway

# ── 1. provider gate inside router dispatch ─────────────────────────

class _SlowProvider(MockProvider):
    def __init__(self, delay=0.1, **kw):
        super().__init__(**kw)
        self.delay = delay
        self.current = 0
        self.peak = 0
        self._lock = threading.Lock()

    def chat(self, messages, params=None, **kw):
        with self._lock:
            self.current += 1
            self.peak = max(self.peak, self.current)
        try:
            time.sleep(self.delay)
            return super().chat(messages, params, **kw)
        finally:
            with self._lock:
                self.current -= 1


def _router(provider, **kw):
    kw.setdefault("budget_mode", "unlimited")
    router = LLMRouter(**kw)
    router.add(provider, name="slow", primary=True)
    return router


def test_provider_peak_capped_groups_queue_at_gate():
    provider = _SlowProvider(delay=0.08, model="m")
    router = _router(provider, provider_concurrency=3,
                     provider_owner_reserve=1)
    # 20 saturated public groups at once.
    threads = [threading.Thread(
        target=lambda: router.chat([Message.user("hi")]))
        for _ in range(20)]
    start = time.monotonic()
    [t.start() for t in threads]
    [t.join() for t in threads]
    elapsed = time.monotonic() - start
    # Public work may use limit-reserve = 2 slots; peak never
    # exceeds the gate, and certainly never the 20-way stampede.
    # Peak == 2 is the direct proof of 2-slot parallelism (not
    # serial, reserve intact); the old wall-clock bound
    # (elapsed < serial * 0.75) measured host load, not the gate —
    # wave-31 campaign under parallel builders: 2.98 s with the
    # gate behaving exactly as pinned here.
    assert provider.peak == 2
    stats = router.provider_gate_stats()["providers"]["slow"]
    assert stats["peak"] == 2 and stats["calls"] == 20
    assert stats["queued_peak"] >= 10  # queued at gate, visibly
    assert elapsed < 20 * 0.08 * 3  # sanity: no pathological stall


def test_owner_not_starved_behind_public_backlog():
    provider = _SlowProvider(delay=0.25, model="m")
    router = _router(provider, provider_concurrency=2,
                     provider_owner_reserve=1)
    public = [threading.Thread(
        target=lambda: router.chat([Message.user("group")]))
        for _ in range(8)]
    [t.start() for t in public]
    time.sleep(0.05)  # public backlog saturated + queued
    start = time.monotonic()
    with provider_gate_priority("owner"):
        response = router.chat([Message.user("owner now")])
    owner_latency = time.monotonic() - start
    assert response.ok
    # Reserve slot: owner runs immediately (one provider delay),
    # not behind 8 queued public calls (~4 rounds).
    assert owner_latency < 0.45, owner_latency
    [t.join() for t in public]
    admitted = router.provider_gate_stats()["providers"]["slow"]
    assert admitted["admitted"]["owner"] == 1


def test_gate_aging_background_not_starved():
    gate = ProviderConcurrencyGate(1, owner_reserve=0, aging_s=0.05)
    order = []
    release = threading.Event()

    def hold():
        with gate.slot("p", "standard"):
            release.wait(timeout=5)

    holder = threading.Thread(target=hold)
    holder.start()
    time.sleep(0.05)
    bg = threading.Thread(target=lambda: (
        gate.slot("p", "background").__enter__(),
        order.append("background")))
    bg.start()
    time.sleep(0.3)  # background ages past fresh standard
    std = threading.Thread(target=lambda: (
        gate.slot("p", "standard").__enter__(),
        order.append("standard")))
    std.start()
    time.sleep(0.05)
    release.set()
    holder.join(); bg.join(); std.join()
    assert order[0] == "background"


def test_streaming_and_embed_share_gate():
    provider = _SlowProvider(delay=0.01, model="m")
    router = _router(provider, provider_concurrency=2)
    chunks = list(router.chat_stream([Message.user("hi")],
                                     gate_priority="owner"))
    assert any(c.response is not None and c.response.ok
               for c in chunks)
    assert router.embed(["x"], gate_priority="background")
    stats = router.provider_gate_stats()["providers"]["slow"]
    assert stats["calls"] == 2
    assert stats["admitted"] == {"owner": 1, "background": 1}


def test_gate_sizing_from_envelope_and_env(monkeypatch):
    tune = SimpleNamespace(sizing=SimpleNamespace(
        provider_gate_width=24, lane_interactive_reserve=4,
        group_actor_parallelism=32, context_budget_tokens=12000))
    assert provider_width_from_tune(tune) == 24
    assert group_workers_from_tune(tune) == 32
    assert snapshot_keep_from_tune(tune) == 120
    embedded = SimpleNamespace(sizing=SimpleNamespace(
        provider_gate_width=2, group_actor_parallelism=2,
        context_budget_tokens=12000))
    assert provider_width_from_tune(embedded) == 2
    assert group_workers_from_tune(embedded) == 2
    # Capability invariant: snapshot width identical on embedded.
    assert snapshot_keep_from_tune(embedded) == 120
    monkeypatch.setenv("NM_PROVIDER_GATE_WIDTH", "5")
    router = _router(MockProvider(model="m"), tune=tune)
    assert router.provider_gate.default_limit == 5  # env pin wins
    monkeypatch.delenv("NM_PROVIDER_GATE_WIDTH")
    router2 = _router(MockProvider(model="m"))
    router2.set_tune(tune)
    assert router2.provider_gate.default_limit == 24


# ── 2. outbox lanes in gateway send path ────────────────────────────

class _SlowAdapter(ChatAdapter):
    name = "fake"

    def __init__(self, delay=0.08):
        self.delay = delay
        self.sent = []
        self._lock = threading.Lock()

    def run(self, handler):
        pass

    def send(self, chat, text, *, reply_to=""):
        time.sleep(self.delay)
        with self._lock:
            self.sent.append((chat.key, text))
        return SendResult(ok=True, platform="fake",
                          message_id=f"m{len(self.sent)}")


def _gateway(adapter, **kw):
    kw.setdefault("durable_outbox", False)
    return ChatGateway({"fake": adapter}, **kw)


def _chat(gid):
    return ChatRef(platform="fake", chat_id=f"-{gid}",
                   kind=ChatKind.GROUP)


def test_outbox_cross_chat_parallel_per_chat_fifo_dedupe():
    adapter = _SlowAdapter(delay=0.08)
    gw = _gateway(adapter, outbox_lane_workers=16)
    try:
        start = time.monotonic()
        futures = []
        for gid in range(10):
            for n in range(2):
                futures.append(gw.send_async(
                    "fake", _chat(gid), f"g{gid}-{n}",
                    send_id=f"s{gid}-{n}"))
        # Dedupe: same send id returns the original future.
        dupe = gw.send_async("fake", _chat(0), "g0-0 again",
                             send_id="s0-0")
        assert dupe is futures[0]
        results = [f.result(timeout=10) for f in futures]
        elapsed = time.monotonic() - start
        assert all(r.ok for r in results)
        # 20 sends x 0.08s: serial 1.6s, lanes ~2 rounds.
        assert elapsed < 0.6, elapsed
        assert len(adapter.sent) == 20  # dedupe sent once
        for gid in range(10):
            mine = [t for k, t in adapter.sent
                    if k == f"fake:-{gid}"]
            assert mine == [f"g{gid}-0", f"g{gid}-1"]  # FIFO
        stats = gw.outbox_lane_stats()
        assert stats["deduped"] == 1 and stats["sent"] == 20
    finally:
        gw.stop()


def test_outbox_sync_send_and_retry_blocks_only_its_chat():
    class Flaky(_SlowAdapter):
        def __init__(self):
            super().__init__(delay=0.02)
            self.attempts = {}

        def send(self, chat, text, *, reply_to=""):
            n = self.attempts.get(chat.key, 0) + 1
            self.attempts[chat.key] = n
            if chat.key == "fake:-1" and n < 4:
                raise RuntimeError("platform hiccup")
            return super().send(chat, text, reply_to=reply_to)

    adapter = Flaky()
    gw = _gateway(adapter, outbox_lane_workers=8)
    try:
        start = time.monotonic()
        slow_chat = gw.send_async("fake", _chat(1), "retry me")
        others = [gw.send_async("fake", _chat(g), "fast")
                  for g in range(2, 8)]
        assert all(f.result(timeout=10).ok for f in others)
        others_elapsed = time.monotonic() - start
        assert slow_chat.result(timeout=10).ok
        # Other chats finished while chat 1 was still retrying.
        assert others_elapsed < 0.3
        # Sync API unchanged, still lane-ordered.
        assert gw.send("fake", _chat(2), "sync").ok
        assert gw.outbox_lane_stats()["retries"] >= 1
    finally:
        gw.stop()


def test_outbox_lanes_fallback_when_disabled(monkeypatch):
    adapter = _SlowAdapter(delay=0)
    gw = _gateway(adapter, outbox_lane_workers=0)
    try:
        assert gw.send("fake", _chat(1), "inline").ok
        assert gw.send_async("fake", _chat(1), "inline2") \
            .result(timeout=5).ok
        assert [t for _, t in adapter.sent] == ["inline", "inline2"]
    finally:
        gw.stop()


# ── 3. context snapshot in brain prompt assembly ────────────────────

def _brain():
    brain = object.__new__(PartnerBrain)
    brain.context = SimpleNamespace(extras={})
    brain.settings = SimpleNamespace(memory=SimpleNamespace(
        context_budget_tokens=12000))
    return brain


def _message(platform, chat_id, kind):
    return ChatMessage(
        chat=ChatRef(platform=platform, chat_id=chat_id, kind=kind),
        incoming=True, text="hi", sender="someone", media=[],
        reply_to="", mentioned=False, ts=time.time(),
        message_id="m1", meta={})


def _categories(brain, own_key):
    return {
        "background": (
            brain._tagged(["TG1-ROOM"], "telegram:-1")
            + brain._tagged(["WA2-ROOM"], "whatsapp:2@g.us")
            + brain._tagged(["OWN-ROOM"], own_key)),
        "memories": brain._tagged(["OWNER-PRIVATE-MEMORY"], "",
                                  owner_private=True),
        "proactive": brain._tagged(["CROSS-CHAT-RECALL"], "",
                                   owner_private=True),
        "continuity": brain._tagged(["OWNER-CONTINUITY"], "",
                                    owner_private=True),
    }


@pytest.mark.parametrize("platform,chat_id,kind,is_owner,own", [
    ("telegram-bot", "-1", ChatKind.GROUP, False, "telegram:-1"),
    ("whatsapp", "2@g.us", ChatKind.GROUP, False, "whatsapp:2@g.us"),
    # Stranger DM on the public bot: restricted, no owner context.
    # (The OWNER's DM on the same surface is ungated since the
    # 2026-12-22 identity+audience correction — pinned in
    # test_snapshot_owner_ungated_dm_gets_everything below.)
    ("telegram-bot", "42", ChatKind.DM, False, "telegram-bot:42"),
    ("telegram-personal", "99", ChatKind.DM, False,
     "telegram-personal:99"),
    # Owner speaking in a group: group prompt, own-room only.
    ("whatsapp", "2@g.us", ChatKind.GROUP, True, "whatsapp:2@g.us"),
])
def test_snapshot_zero_leakage_restricted_surfaces(
        platform, chat_id, kind, is_owner, own):
    brain = _brain()
    message = _message(platform, chat_id, kind)
    scope, snap = brain.assemble_context_snapshot(
        message, is_owner=is_owner,
        categories=_categories(brain, own))
    prompt = "\n".join(
        ln for lines in snap.values() for ln in lines)
    assert "OWNER-PRIVATE-MEMORY" not in prompt
    assert "CROSS-CHAT-RECALL" not in prompt
    assert "OWNER-CONTINUITY" not in prompt
    if own != "telegram:-1":
        assert "TG1-ROOM" not in prompt
    if own != "whatsapp:2@g.us":
        assert "WA2-ROOM" not in prompt
    assert scope["restricted"] and not scope["allow_cross_chat"]


@pytest.mark.parametrize("platform", [
    "telegram-personal",
    # Identity + audience (owner correction 2026-12-22): the
    # owner's DM is a private audience on EVERY surface, public
    # bot included — full owner context there is sovereignty,
    # not leakage. Strangers/groups above stay restricted.
    "telegram-bot",
])
def test_snapshot_owner_ungated_dm_gets_everything(platform):
    brain = _brain()
    message = _message(platform, "42", ChatKind.DM)
    scope, snap = brain.assemble_context_snapshot(
        message, is_owner=True,
        categories=_categories(brain, f"{platform}:42"))
    prompt = "\n".join(
        ln for lines in snap.values() for ln in lines)
    assert "OWNER-PRIVATE-MEMORY" in prompt
    assert "CROSS-CHAT-RECALL" in prompt
    assert scope["allow_owner_private"] and scope["allow_cross_chat"]


def test_history_origin_scope():
    scope = {"chat_key": "telegram:-1", "allow_cross_chat": False}
    assert PartnerBrain._origin_in_scope(
        "telegram-bot:-1", scope, ChatKind.GROUP)
    assert PartnerBrain._origin_in_scope(
        "telegram:-1", scope, ChatKind.GROUP)
    assert not PartnerBrain._origin_in_scope(
        "telegram-bot:-2", scope, ChatKind.GROUP)
    assert not PartnerBrain._origin_in_scope(
        "whatsapp:2@g.us", scope, ChatKind.GROUP)


# ── 4. slow-work auto-detection / offload ───────────────────────────

def _group_msg(text, gid=1, meta=None, media=None):
    chat = SimpleNamespace(platform="telegram-bot", chat_id=f"-{gid}",
                           kind="group", thread_id="",
                           key=f"telegram-bot:-{gid}")
    return SimpleNamespace(chat=chat, sender_id="u1",
                           message_id=f"{gid}-{text[:8]}-{id(text)}",
                           text=text, meta=meta or {},
                           media=media or [])


def test_classify_slow_turn():
    assert classify_slow_turn(_group_msg("/mission new research x"))[0]
    assert classify_slow_turn(_group_msg("/searchdeep topic"))[0]
    assert classify_slow_turn(
        _group_msg("please deep research this market"))[0]
    assert classify_slow_turn(_group_msg("x" * 5000))[0]
    assert not classify_slow_turn(_group_msg("/mission status"))[0]
    assert not classify_slow_turn(_group_msg("/help"))[0]
    assert not classify_slow_turn(_group_msg("hello everyone"))[0]
    # Owner force-inline wins over every signal.
    assert not classify_slow_turn(
        _group_msg("/mission new research x --inline"),
        owner_command=True)[0]
    assert not classify_slow_turn(
        _group_msg("/research x", meta={"force_inline": True}))[0]


def test_slow_auto_offload_ack_order_fast_unaffected():
    rt = GroupTurnRuntime(workers=4)
    events = []
    lock = threading.Lock()

    def record(event):
        with lock:
            events.append(event)

    try:
        slow = rt.submit(
            _group_msg("/mission new research the thing"),
            lambda m: (time.sleep(0.4), record("slow-done"),
                       "done")[2],
            ack=lambda m, reason: record(f"ack:{reason}"),
            on_slow_done=lambda r: record("callback"))
        fast = rt.submit(_group_msg("hello", gid=1),
                         lambda m: record("fast") or "fast")
        ack = slow.result(timeout=5)
        assert ack["offloaded"] is True
        assert ack["reason"].startswith("command:")
        assert fast.result(timeout=5) == "fast"
        # Ack landed before fast turn and long before completion.
        assert events[0].startswith("ack:")
        assert events[1] == "fast"
        assert slow.slow_future.result(timeout=5) == "done"
        assert events[-2:] == ["slow-done", "callback"]
        stats = rt.stats()["stats"]
        assert stats["offloaded"] == 1
        assert stats["slow_completed"] == 1
    finally:
        rt.shutdown()


def test_slow_failure_surfaces_and_group_moves_on():
    rt = GroupTurnRuntime(workers=4)
    errors = []
    try:
        slow = rt.submit(
            _group_msg("/research boom"),
            lambda m: (_ for _ in ()).throw(RuntimeError("kaboom")),
            on_slow_error=errors.append)
        nxt = rt.submit(_group_msg("next", gid=1), lambda m: "next")
        assert slow.result(timeout=5)["offloaded"] is True
        assert nxt.result(timeout=5) == "next"
        with pytest.raises(RuntimeError):
            slow.slow_future.result(timeout=5)
        assert errors and "kaboom" in str(errors[0])
        assert rt.stats()["stats"]["slow_failed"] == 1
    finally:
        rt.shutdown()


def test_saturated_groups_owner_latency_and_sizing():
    tune = SimpleNamespace(sizing=SimpleNamespace(
        group_actor_parallelism=12, provider_gate_width=12,
        lane_interactive_reserve=2, context_budget_tokens=12000))
    rt = GroupTurnRuntime(tune=tune)
    try:
        assert rt.stats()["workers"] == 12
        futures = []
        start = time.monotonic()
        for gid in range(1, 21):
            for n in range(3):
                msg = _group_msg(f"turn {n}", gid=gid)
                msg.message_id = f"{gid}-{n}"
                futures.append(rt.submit(
                    msg, lambda m: time.sleep(0.05) or "ok"))
        owner_chat = SimpleNamespace(
            platform="telegram-personal", chat_id="42", kind="dm",
            thread_id="", key="telegram-personal:42")
        owner_msg = SimpleNamespace(
            chat=owner_chat, sender_id="42", message_id="o1",
            text="now", meta={}, media=[])
        owner_start = time.monotonic()
        owner = rt.submit(owner_msg, lambda m: "owner", owner=True)
        assert owner.result(timeout=5) == "owner"
        owner_latency = time.monotonic() - owner_start
        [f.result(timeout=10) for f in futures]
        elapsed = time.monotonic() - start
        assert owner_latency < 0.3, owner_latency
        assert elapsed < 60 * 0.05 / 3, elapsed
    finally:
        rt.shutdown()
