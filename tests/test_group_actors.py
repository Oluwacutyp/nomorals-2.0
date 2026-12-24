"""Greatest-approach group architecture: actors + departments proof."""
from __future__ import annotations

import threading
import time
from types import SimpleNamespace

from nomorals.agents.partner.group_actors import (
    ContextCache, DurableInbox, ProviderGate, ShardRing,
)
from nomorals.agents.partner.group_runtime import GroupTurnRuntime


def _msg(platform, gid, n, sender="u1"):
    if platform == "whatsapp":
        chat_id, key = f"{gid}@g.us", f"whatsapp:{gid}@g.us"
    else:
        chat_id, key = f"-{gid}", f"{platform}:-{gid}"
    chat = SimpleNamespace(platform=platform, chat_id=chat_id,
                           kind="group", thread_id="", key=key)
    return SimpleNamespace(chat=chat, sender_id=sender,
                           message_id=f"{gid}-{n}", text=f"turn {n}",
                           meta={})


def test_durable_inbox_dedupe_replay_after_crash(tmp_path):
    path = str(tmp_path / "inbox.sqlite3")
    rt = GroupTurnRuntime(workers=4, inbox_path=path)
    gate = threading.Event()
    fut = rt.submit(_msg("telegram-bot", 1, 0),
                    lambda m: (gate.wait(timeout=5), "done")[1])
    # Redelivery while in flight: deduped, handler once.
    dupe = rt.submit(_msg("telegram", 1, 0), lambda m: "dupe-ran")
    gate.set()
    assert fut.result(timeout=5) == "done"
    assert dupe.result(timeout=5) == "done"
    # Simulate crash: append an event that never ran, new runtime.
    rt.inbox.append("whatsapp", "whatsapp:9@g.us", "9-0", {
        "platform": "whatsapp", "chat_id": "9@g.us", "kind": "group",
        "chat_key": "whatsapp:9@g.us", "sender_id": "u9",
        "message_id": "9-0", "text": "replay me"})
    rt.shutdown()
    rt2 = GroupTurnRuntime(workers=4, inbox_path=path)
    try:
        seen = []
        assert rt2.replay_pending(
            lambda m: seen.append(m.text) or "ok") == 1
        deadline = time.monotonic() + 5
        while not seen and time.monotonic() < deadline:
            time.sleep(0.01)
        assert seen == ["replay me"]
        assert rt2.inbox.stats()["by_status"].get("done") == 2
    finally:
        rt2.shutdown()


def test_actor_supervision_restart_preserves_mailbox():
    rt = GroupTurnRuntime(workers=4)
    try:
        def handler(message):
            if message.text == "turn 0":
                raise RuntimeError("boom")
            return message.text

        bad = rt.submit(_msg("telegram-bot", 5, 0), handler)
        good = rt.submit(_msg("telegram-bot", 5, 1), handler)
        other = rt.submit(_msg("whatsapp", 5, 1), handler)
        try:
            bad.result(timeout=5)
            raise AssertionError("expected failure")
        except RuntimeError:
            pass
        assert good.result(timeout=5) == "turn 1"
        assert other.result(timeout=5) == "turn 1"
        actor = rt.actors["telegram:-5"]
        assert actor.restarts == 1 and actor.processed == 1
        assert "boom" in actor.last_error
    finally:
        rt.shutdown()


def test_provider_gate_caps_concurrency():
    gate = ProviderGate(default_limit=2)
    peak = 0
    current = 0
    lock = threading.Lock()

    def work():
        nonlocal peak, current
        with gate.slot("groq"):
            with lock:
                current += 1
                peak = max(peak, current)
            time.sleep(0.05)
            with lock:
                current -= 1

    threads = [threading.Thread(target=work) for _ in range(10)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert peak == 2
    assert gate.stats()["groq"]["calls"] == 10


def test_slow_offload_acks_in_order_group_moves_on():
    rt = GroupTurnRuntime(workers=4)
    done = threading.Event()
    try:
        slow = rt.submit(
            _msg("telegram-bot", 3, 0),
            lambda m: time.sleep(0.4) or "slow-done",
            slow=True, on_slow_done=lambda r: done.set())
        nxt = rt.submit(_msg("telegram-bot", 3, 1),
                        lambda m: "next")
        assert slow.result(timeout=5)["offloaded"] is True
        assert nxt.result(timeout=5) == "next"  # did not wait 0.4s
        assert done.wait(timeout=5)
        assert rt.stats()["stats"]["offloaded"] == 1
    finally:
        rt.shutdown()


def test_outbox_lanes_fifo_dedupe_retry():
    rt = GroupTurnRuntime(workers=4)
    try:
        sent = []
        attempts = {"n": 0}

        def flaky():
            attempts["n"] += 1
            if attempts["n"] < 3:
                raise RuntimeError("platform hiccup")
            sent.append("a1")
            return "ok"

        f1 = rt.outbox.send("telegram:-1", "s1", flaky)
        f2 = rt.outbox.send("telegram:-1", "s1", lambda: "dupe")
        f3 = rt.outbox.send("telegram:-1", "s2",
                            lambda: sent.append("a2") or "ok2")
        assert f1.result(timeout=5) == "ok"
        assert f2.result(timeout=5) == "ok"
        assert f3.result(timeout=5) == "ok2"
        assert sent == ["a1", "a2"]  # FIFO, deduped, retried
    finally:
        rt.shutdown()


def test_shard_ring_balance_and_minimal_movement():
    keys = [f"telegram:-{i}" for i in range(600)] + \
           [f"whatsapp:{i}@g.us" for i in range(600)]
    ring = ShardRing(["a", "b", "c"])
    dist = ring.distribution(keys)
    assert all(250 < n < 550 for n in dist.values()), dist
    plan = ring.rebalance_plan(keys, ["a", "b", "c", "d"])
    assert 0 < plan["moved"] < len(keys) // 2


def test_context_snapshot_compaction_and_scope():
    rt = GroupTurnRuntime(workers=2)
    try:
        records = (
            [{"chat_key": "telegram:-1", "text": f"line {i}"}
             for i in range(100)]
            + [{"chat_key": "whatsapp:2@g.us", "text": "WA-SECRET"},
               {"chat_key": "telegram:-1", "text": "OWNER",
                "owner_private": True}])
        snap = rt.context_snapshot(_msg("telegram-bot", 1, 0), records)
        assert snap.compacted == 60
        assert len(snap.lines) == 41
        assert "WA-SECRET" not in " ".join(snap.lines)
        assert "OWNER" not in snap.lines
        again = rt.context_snapshot(_msg("telegram-bot", 1, 0), records)
        assert again.version == snap.version
        assert rt.context_cache.stats()["hits"] == 1
    finally:
        rt.shutdown()


def test_metrics_per_group_and_platform():
    rt = GroupTurnRuntime(workers=8)
    try:
        futs = [rt.submit(_msg("telegram-bot", g, 0), lambda m: "ok")
                for g in range(1, 6)]
        futs += [rt.submit(_msg("whatsapp", g, 0), lambda m: "ok")
                 for g in range(1, 6)]
        [f.result(timeout=5) for f in futs]
        snap = rt.metrics.snapshot()
        assert snap["platforms"]["telegram-bot"]["processed"] == 5
        assert snap["platforms"]["whatsapp"]["processed"] == 5
        assert len(snap["groups"]) == 10
    finally:
        rt.shutdown()
