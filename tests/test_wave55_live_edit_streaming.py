"""Wave 55: live-edit streaming old-slow regression audit.

Reproduced roots (fake legs only, no network):
* ONE sender thread: a slow/flood-sleeping edit froze every other
  display behind it (per-message throttle, global stall).
* A failed/429 in-flight tick requeued OVER a newer pending/final
  item — finals silently eaten, stale text repainted.
* Tick submits reset the failure count: a dead message ticked at
  1/s was retried forever, never dropped.
* WhatsApp queue_live_edit dropped final=True (only leg): finals
  waited the tick interval, stale ticks could overwrite them.
* Bot API queued final slept inside _api's 429 retry (up to ~2min)
  in the sender lane; WhatsApp/Discord flood verdicts were counted
  as failures instead of backoff.
* Confirm countdown ticks dropped buttons (keyboard stripped on
  first tick); slots/command-progress finals never passed
  final=True to the queue.
* Session pre-throttle + queue throttle in series (phase lag), and
  a synchronous session final could be overwritten by a queued
  tick landing after it.
* Discord paid fetch_channel+fetch_message+edit per tick.

Fix shape: bounded-parallel per-message lanes, final priority,
sequence guard, supersede barrier, flood_guard (no in-lane sleep),
buttons on ticks, one gate (the queue) owns spacing.
"""
from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest

from nomorals.social.chat.live_edit import (
    LiveEditQueue,
    LiveEditRateLimited,
    LiveEditSession,
    LiveEditTransport,
    adapter_transport,
    capability_for,
)

BUTTONS = [[("Open", "open"), ("Close", "close")]]


def _chat(platform="telegram-bot", chat_id="7"):
    return SimpleNamespace(platform=platform, chat_id=chat_id,
                           kind="dm", key=f"{platform}:{chat_id}")


# ── queue lanes / speed proof ─────────────────────────────────

def test_slow_message_does_not_block_other_displays():
    """Speed proof: B lands while A is still in flight (old shape:
    B waited A's full round-trip behind the single sender)."""
    landed = []
    started = threading.Event()

    def send(chat_id, message_id, item):
        if message_id == "A":
            started.set()
            time.sleep(0.6)
        landed.append((message_id, time.monotonic()))
        return True

    queue = LiveEditQueue(send, min_interval_s=0.0)
    try:
        t0 = time.monotonic()
        queue.submit("c", "A", "a")
        assert started.wait(2)
        queue.submit("c", "B", "b")
        queue.submit("c", "C", "c")
        deadline = time.monotonic() + 0.4
        while time.monotonic() < deadline and len(landed) < 2:
            time.sleep(0.01)
        # B and C landed well before A's 0.6s send finished.
        assert [m for m, _ in landed] == ["B", "C"]
        assert landed[0][1] - t0 < 0.4
        assert queue.flush(timeout=3)
    finally:
        queue.stop()


def test_submit_never_blocks_and_coalesces_latest_only():
    landed = []
    gate = threading.Event()

    def send(chat_id, message_id, item):
        gate.wait(3)
        landed.append(item.text)
        return True

    queue = LiveEditQueue(send, min_interval_s=0.0)
    try:
        t0 = time.monotonic()
        for i in range(50):
            queue.submit("c", "m", f"tick {i}")
        assert time.monotonic() - t0 < 0.2  # submit is not network
        gate.set()
        assert queue.flush(timeout=3)
        # First taken + latest only: 48 coalesced away, never a
        # 50-edit replay queue.
        assert landed[-1] == "tick 49"
        assert len(landed) <= 2
        assert queue.stats["coalesced"] >= 47
    finally:
        gate.set()
        queue.stop()


def test_final_outranks_queued_ticks():
    landed = []
    gate = threading.Event()
    first = threading.Event()

    def send(chat_id, message_id, item):
        if not first.is_set():
            first.set()
            gate.wait(3)
        landed.append((message_id, item.text, item.final))
        return True

    queue = LiveEditQueue(send, min_interval_s=0.0, max_workers=1)
    try:
        queue.submit("c", "x", "blocker")
        assert first.wait(2)
        queue.submit("c", "t1", "tick1")
        queue.submit("c", "t2", "tick2")
        queue.submit("c", "f", "FINAL", buttons=BUTTONS, final=True)
        gate.set()
        assert queue.flush(timeout=3)
        order = [m for m, _, _ in landed]
        assert order.index("f") < order.index("t1")
        assert landed[order.index("f")][2] is True
    finally:
        gate.set()
        queue.stop()


def test_rate_limited_tick_never_clobbers_final():
    """The eaten-final bug: 429 requeue overwrote the pending
    final with the stale tick."""
    calls = []
    gate = threading.Event()

    def send(chat_id, message_id, item):
        calls.append((item.text, item.buttons, item.final))
        if len(calls) == 1:
            gate.wait(3)
            raise LiveEditRateLimited(0.05)
        return True

    queue = LiveEditQueue(send, min_interval_s=0.0)
    try:
        queue.submit("c", "1", "old tick")
        time.sleep(0.1)
        queue.submit("c", "1", "FINAL", buttons=BUTTONS, final=True)
        gate.set()
        assert queue.flush(timeout=3)
        assert calls[-1] == ("FINAL", BUTTONS, True)
        assert [c[0] for c in calls] == ["old tick", "FINAL"]
    finally:
        gate.set()
        queue.stop()


def test_failed_tick_never_clobbers_newer_and_dead_message_drops():
    calls = []

    def send(chat_id, message_id, item):
        calls.append(item.text)
        return False

    queue = LiveEditQueue(send, min_interval_s=0.01)
    try:
        # A ticker submitting fresh text every pass must not reset
        # the failure budget (old shape: retried forever).
        for i in range(6):
            queue.submit("c", "dead", f"tick {i}")
            time.sleep(0.05)
        assert queue.flush(timeout=3)
        assert queue.pending_count() == 0
        # Bounded per registration (drop after 3); no retry storm
        # once dropped and the ticker stops.
        assert len(calls) <= 18
        settled = len(calls)
        time.sleep(0.15)
        assert len(calls) == settled
    finally:
        queue.stop()


def test_sequence_guard_drops_stale_out_of_order_tick():
    landed = []
    queue = LiveEditQueue(
        lambda c, m, item: landed.append(item.text) or True,
        min_interval_s=0.0)
    try:
        queue.submit("c", "1", "newer", sequence=5, stream="s1")
        assert queue.flush(timeout=3)
        # Racing producer delivers an older render late: dropped.
        queue.submit("c", "1", "stale", sequence=3, stream="s1")
        queue.submit("c", "1", "newest", sequence=6, stream="s1")
        assert queue.flush(timeout=3)
        assert landed == ["newer", "newest"]
        # A NEW stream reusing the message is not stale.
        queue.submit("c", "1", "fresh stream", sequence=1,
                     stream="s2")
        assert queue.flush(timeout=3)
        assert landed[-1] == "fresh stream"
    finally:
        queue.stop()


def test_supersede_barrier_drops_pending_and_blocks_ticks():
    landed = []
    gate = threading.Event()
    started = threading.Event()

    def send(chat_id, message_id, item):
        started.set()
        gate.wait(3)
        landed.append(item.text)
        return True

    queue = LiveEditQueue(send, min_interval_s=0.0)
    try:
        queue.submit("c", "1", "in flight")
        assert started.wait(2)
        queue.submit("c", "1", "pending tick")
        done = []
        t = threading.Thread(
            target=lambda: done.append(queue.supersede("c", "1")))
        t.start()
        time.sleep(0.1)
        assert done == []  # waiting out the in-flight tick
        gate.set()
        t.join(3)
        assert done == [True]
        queue.submit("c", "1", "late tick")  # blocked by guard
        assert queue.flush(timeout=3)
        assert landed == ["in flight"]
        queue.release_final("c", "1")
        queue.submit("c", "1", "reused", sequence=1, stream="next")
        assert queue.flush(timeout=3)
        assert landed[-1] == "reused"
    finally:
        gate.set()
        queue.stop()


def test_flood_backoff_is_not_failure_and_final_lands():
    calls = []

    def send(chat_id, message_id, item):
        calls.append(item.text)
        if len(calls) <= 4:  # more floods than failure budget (3)
            raise LiveEditRateLimited(0.02)
        return True

    queue = LiveEditQueue(send, min_interval_s=0.0)
    try:
        queue.submit("c", "1", "FINAL", buttons=BUTTONS, final=True)
        assert queue.flush(timeout=5)
        assert calls[-1] == "FINAL"
        assert queue.stats["rate_limited"] == 4
        assert queue.stats["failed"] == 0
    finally:
        queue.stop()


# ── session: monotonic, coalescing, final barrier ─────────────

class _FakeQueueAdapter:
    """Adapter whose queue is a REAL LiveEditQueue over a fake leg."""
    name = "telegram-bot"

    def __init__(self, leg):
        self.leg = leg  # (chat_id, message_id, item) -> bool
        self.queue = LiveEditQueue(leg, min_interval_s=0.05)
        self.edited = []
        self.sent = []

    def send(self, chat, text, buttons=None, origin_command=None):
        self.sent.append(text)
        return SimpleNamespace(ok=True, message_id="42")

    def queue_live_edit(self, chat, message_id, text, **kw):
        return self.queue.submit(
            str(chat.chat_id), str(message_id), text,
            buttons=kw.get("buttons"),
            parse_mode=kw.get("parse_mode") or "",
            origin_command=kw.get("origin_command") or "",
            context=chat, final=bool(kw.get("final")),
            sequence=kw.get("sequence"), stream=kw.get("stream") or "")

    def supersede_live_edit(self, chat, message_id):
        return self.queue.supersede(str(chat.chat_id), str(message_id))

    def release_live_edit(self, chat, message_id):
        self.queue.release_final(str(chat.chat_id), str(message_id))

    def edit_message(self, chat, message_id, text, buttons=None,
                     parse_mode="", origin_command=""):
        self.edited.append((text, buttons))
        return {"ok": True, "message_id": message_id}


def test_session_final_never_overwritten_by_queued_tick():
    landed = []
    adapter = _FakeQueueAdapter(
        lambda c, m, item: landed.append(("queue", item.text)) or True)
    try:
        session = LiveEditSession(
            adapter_transport(adapter, _chat()),
            capability_for("telegram-bot"))
        session.start()
        for i in range(20):
            session.append(f" token{i}")
        result = session.finish("complete answer", buttons=BUTTONS)
        assert result.ok
        assert adapter.edited == [("complete answer", BUTTONS)]
        # Nothing queued lands after the final.
        assert adapter.queue.flush(timeout=3)
        time.sleep(0.15)
        assert all("complete" not in t for _, t in landed)
        # Coalescing transport: updates submitted at once, queue
        # coalesced them (not 20 network edits).
        assert len(landed) <= 3
    finally:
        adapter.queue.stop()


def test_session_monotonic_and_buttons_only_on_final():
    edits = []
    transport = LiveEditTransport(
        send=lambda text, buttons: "9",
        edit=lambda mid, text, buttons: edits.append((text, buttons))
        or True)
    now = [100.0]
    session = LiveEditSession(
        transport, capability_for("telegram-bot"),
        clock=lambda: now[0], sleeper=lambda s: now.__setitem__(
            0, now[0] + s))
    session.start()
    assert session.update("hello")
    now[0] += 2
    assert not session.update("hell")       # shrink: dropped
    assert not session.update("hallo world")  # revise: dropped
    assert session.update("hello world")
    result = session.finish("hello world!", buttons=BUTTONS)
    assert result.ok
    assert result.updates_dropped_nonmonotonic == 2
    assert edits[-1] == ("hello world!", BUTTONS)
    assert all(b is None for _, b in edits[:-1])


# ── fake adapter legs: TG bot / TG user / WA / Discord ────────

def test_whatsapp_queue_final_passthrough_and_floodwait():
    from nomorals.social.chat.whatsapp import WhatsAppAdapter
    adapter = object.__new__(WhatsAppAdapter)
    seen = []
    gate = threading.Event()

    def leg(c, m, item):
        gate.wait(3)
        seen.append((item.text, item.buttons, item.final))
        return True

    adapter._live_edit = LiveEditQueue(leg, min_interval_s=0.0)
    try:
        assert adapter.queue_live_edit(
            _chat("whatsapp"), "M1", "FINAL", buttons=BUTTONS,
            final=True)
        assert adapter.queue_live_edit(
            _chat("whatsapp"), "M1", "stale tick")
        gate.set()
        assert adapter._live_edit.flush(timeout=3)
        assert seen == [("FINAL", BUTTONS, True)]
    finally:
        adapter._live_edit.stop()

    # Flood verdict on the final leg raises backoff, not failure.
    adapter2 = object.__new__(WhatsAppAdapter)
    adapter2.connected = threading.Event()
    adapter2.connected.set()
    adapter2.edit_message = lambda chat, mid, text, buttons=None, \
        origin_command="": {"ok": False,
                            "error": "429 rate limit retry_after 4"}
    item = SimpleNamespace(text="x", buttons=BUTTONS, final=True,
                           origin_command="", context=_chat("whatsapp"))
    with pytest.raises(LiveEditRateLimited) as exc:
        adapter2._send_live_edit("7", "M1", item)
    assert exc.value.retry_after_s == 4.0


def test_telegram_bot_tick_buttons_raw_and_final_flood_guard():
    from nomorals.social.chat.telegram import TelegramBotAdapter
    adapter = TelegramBotAdapter(token="123:abc")
    posts = []

    def fake_post(url, params, *, method):
        posts.append((method, params))
        return {"ok": True, "result": {}}

    adapter._api_post_json = fake_post
    # Tick with authored buttons: ONE raw edit carrying markup,
    # no derivation/weave edit_message detour.
    item = SimpleNamespace(text="⏳ 9s", buttons=BUTTONS, final=False,
                           parse_mode="", origin_command="",
                           context=_chat())
    assert adapter._send_live_edit("7", "42", item) is True
    method, params = posts[-1]
    assert method == "editMessageText"
    assert params["reply_markup"]["inline_keyboard"][0][0]["text"] \
        == "Open"

    # Final on 429: raises LiveEditRateLimited at once — _api must
    # not sleep-retry inside the lane.
    adapter._api_post_json = lambda url, params, *, method: {
        "ok": False, "error_code": 429,
        "description": "Too Many Requests",
        "parameters": {"retry_after": 7}}
    t0 = time.monotonic()
    with pytest.raises(LiveEditRateLimited) as exc:
        adapter.edit_message(_chat(), "42", "final", buttons=BUTTONS,
                             flood_guard=True)
    assert exc.value.retry_after_s == 7.0
    assert time.monotonic() - t0 < 1.0  # no sleep


def test_telegram_userbot_final_action_lines_and_floodwait():
    from nomorals.social.chat.telegram import TelegramAdapter
    adapter = object.__new__(TelegramAdapter)
    adapter._live_edit = LiveEditQueue(adapter._send_live_edit,
                                       min_interval_s=0.0)
    edits = []
    adapter.edit_message = lambda chat, mid, text, buttons=None, \
        parse_mode="", origin_command="": edits.append(
            (text, buttons)) or {"ok": True}
    try:
        assert adapter.queue_live_edit(
            _chat("telegram"), "5", "FINAL", buttons=BUTTONS,
            final=True)
        assert adapter._live_edit.flush(timeout=3)
        assert edits == [("FINAL", BUTTONS)]
    finally:
        adapter._live_edit.stop()
    # FloodWait verdict -> backoff signal with the surface seconds.
    adapter.edit_message = lambda *a, **k: {
        "ok": False,
        "error": "edit_message failed: A wait of 12 seconds is "
                 "required (caused by EditMessageRequest)"}
    item = SimpleNamespace(text="x", buttons=None, final=False,
                           parse_mode="", origin_command="",
                           context=_chat("telegram"))
    with pytest.raises(LiveEditRateLimited) as exc:
        adapter._send_live_edit("7", "5", item)
    assert exc.value.retry_after_s == 12.0


def test_discord_edit_caches_message_and_surfaces_retry_after():
    from nomorals.social.chat.discord import DiscordAdapter
    adapter = object.__new__(DiscordAdapter)
    adapter.stats = {"sent": 0, "send_errors": 0}
    adapter._live_msg_cache = {}
    fetches = []
    edits = []

    class _Msg:
        id = 99

        async def edit(self, **kw):
            edits.append(kw)
            return self

    class _Channel:
        async def fetch_message(self, mid):
            fetches.append(mid)
            return _Msg()

    async def _channel(chat):
        return _Channel()

    adapter._channel = _channel
    adapter._dc = lambda: object()
    adapter._derive_buttons = lambda chat, text, origin_command=None: []
    adapter._view_for = lambda buttons: None

    def run_on_loop(coro, timeout=20.0):
        import asyncio
        return asyncio.new_event_loop().run_until_complete(coro)

    adapter._run_on_loop = run_on_loop
    chat = _chat("discord", "55")
    for text in ("tick 1", "tick 2", "FINAL"):
        result = adapter.edit_message(chat, "99", text, buttons=[])
        assert result.ok
    assert fetches == [99]  # fetched once, edited thrice
    assert [e["content"] for e in edits] == ["tick 1", "tick 2", "FINAL"]

    # 429 surfaces retry_after for the queue's backoff parse.
    class _Boom(Exception):
        status = 429
        retry_after = 3.5

    async def _boom_channel(chat):
        raise _Boom("rate limited")

    adapter._channel = _boom_channel
    adapter._live_msg_cache.clear()
    result = adapter.edit_message(chat, "100", "x", buttons=[])
    assert not result.ok
    assert "retry_after 3.5" in result.error
    from nomorals.social.chat.live_edit import _rate_limit_from_error
    assert _rate_limit_from_error(result.error) == 3.5


def test_progress_reporter_coalescing_emit_one_gate():
    from nomorals.social.chat.progress import ProgressReporter
    emitted = []
    reporter = ProgressReporter(
        emitted.append, title="job", tick_s=0.0,
        coalescing_emit=True)
    reporter.milestone("step one")
    reporter.milestone("step two")  # inside 1s: queue coalesces
    assert len(emitted) == 2
    assert "step two" in emitted[-1]
    reporter.finish("done")
    assert "done" in emitted[-1]
