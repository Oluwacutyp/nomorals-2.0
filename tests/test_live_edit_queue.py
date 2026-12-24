"""Live edits never wait on the network (gapfix151 follow-up).

Owner report 2026-12-02: the seconds on a live display still lapse
1, then 5, then 9 — the gapfix151 ship (sleeps + gates to 1s) did
not change what he sees. Measured root causes
(~/workspace/livetimer-fix-verify/measure.py):

* The ticker thread calls tick() synchronously and tick() blocks on
  emit — the real network edit. Observed cadence = tick_s + edit
  round-trip: a 3s edit shows 1s, 5s, 9s exactly. No sleep value
  fixes that.
* The adapter owns ONE ProgressThrottler for every message: with 4
  ticking displays one got 6 edits, one got 1, one got 0 in 12s —
  winner-take-all starvation, not sharing. The gate must be per
  message, not per adapter.
* Every edit opens a fresh TLS connection (urllib, no keep-alive):
  ~2.75x the cost of a reused one on the same path.

The fix: LiveEditQueue (async, per-message throttle, coalescing)
+ a persistent keep-alive Bot API connection for short posts
(getUpdates stays on HttpClient — a 30s long-poll must never hold
the shared connection). On the pristine base this whole file fails
at import (no LiveEditQueue); on the lane it passes.
"""
from __future__ import annotations

import http.client
import threading
import time
from types import SimpleNamespace

import pytest

from nomorals.social.chat.live_edit import LiveEditQueue
from nomorals.social.chat.progress import ProgressReporter


def _fast_send(record):
    def send(chat_id, message_id, item):
        record.append((chat_id, message_id, item.text, time.monotonic()))
        return True
    return send


def test_submit_never_blocks_on_slow_send() -> None:
    """A 3s send must not stall the submitter: submits return at
    once, and the sender delivers the LATEST text (coalescing)."""
    record: list = []
    send_started = threading.Event()

    def slow_send(chat_id, message_id, item):
        send_started.set()
        time.sleep(0.5)
        record.append((chat_id, message_id, item.text))
        return True

    queue = LiveEditQueue(slow_send, min_interval_s=0.05)
    try:
        assert queue.submit("c", "m", "1") is True
        # Wait until the sender has taken "1" and is inside the
        # slow send: only then can "2" be superseded by "3" (a
        # submit before the sender starts coalesces "1" away).
        assert send_started.wait(timeout=2.0)
        walls = []
        for i in ("2", "3"):
            t0 = time.monotonic()
            assert queue.submit("c", "m", i) is True
            walls.append(time.monotonic() - t0)
        # Every submit returns at once — none waits on the 0.5s send.
        assert max(walls) < 0.2, walls
        assert queue.flush(timeout=3.0) is True
        # First send went out, then the latest ("3") — "2" was
        # superseded, never queued behind.
        assert [t for _, _, t in record] == ["1", "3"]
    finally:
        queue.stop()


def test_per_message_throttle_is_independent() -> None:
    """Two messages ticking at once each get their own 1s slot: the
    second message is not starved by the first's throttle."""
    record: list = []
    queue = LiveEditQueue(_fast_send(record), min_interval_s=0.3)
    try:
        t0 = time.monotonic()
        assert queue.submit("c", "m1", "a") is True
        assert queue.submit("c", "m2", "b") is True
        assert queue.flush(timeout=2.0) is True
        by_msg = {}
        for _, mid, _, at in record:
            by_msg.setdefault(mid, []).append(at - t0)
        # Both messages delivered promptly — neither waited on the
        # other's slot (the old global gate starved the second).
        assert max(by_msg["m1"]) < 0.3, by_msg
        assert max(by_msg["m2"]) < 0.3, by_msg
    finally:
        queue.stop()


def test_two_displays_share_nothing() -> None:
    """The starvation regression, end to end: two reporters sharing
    ONE queue each show every second — on the old shared gate one
    monopolised the slot and the other got 0–1 edits in 12s."""
    from nomorals.social.chat.progress import LIVE_TICK_S

    record: list = []
    queue = LiveEditQueue(_fast_send(record), min_interval_s=0.05)
    try:
        seen: dict[str, list[str]] = {"A": [], "B": []}

        class _Clock:
            def __init__(self) -> None:
                self.now = 0.0

            def __call__(self) -> float:
                return self.now

        clock = _Clock()
        reps = {}
        for name in ("A", "B"):
            def emit(text, _n=name):
                queue.submit("c", _n, text)
            reps[name] = ProgressReporter(
                emit, title=f"job-{name}", clock=clock, tick_s=LIVE_TICK_S)
        clock.now = 1.0
        for rep in reps.values():
            rep.milestone("working")
        # Let the sender pick the milestone texts up before the first
        # tick overwrites them (same pacing as inside the loop).
        time.sleep(0.12)
        for t in (2.0, 3.0, 4.0, 5.0, 6.0):
            clock.now = t
            for rep in reps.values():
                rep.tick()
            # Pace the loop so the sender picks each tick's text up
            # before the next tick overwrites it (the fake clock
            # jumps instantly; the queue runs in real time).
            time.sleep(0.12)
        assert queue.flush(timeout=3.0) is True
        for _, mid, text, _ in record:
            if text and text[0] in "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏":
                seen[mid].append(text.split("\n")[0].rsplit("·", 1)[-1].strip())
        assert seen["A"] == ["0s", "1s", "2s", "3s", "4s", "5s"], seen
        assert seen["B"] == ["0s", "1s", "2s", "3s", "4s", "5s"], seen
    finally:
        queue.stop()


def test_ticker_thread_never_blocks_on_slow_emit() -> None:
    """A real ticker thread with a 0.5s send still submits every
    second — on the old shape the ticker blocked on emit and the
    submits landed 1.5s apart."""
    submits: list[float] = []
    record: list = []

    def slow_send(chat_id, message_id, item):
        time.sleep(0.5)
        record.append(item.text)
        return True

    queue = LiveEditQueue(slow_send, min_interval_s=0.05)
    try:
        t0 = time.monotonic()

        def emit(text):
            submits.append(time.monotonic() - t0)
            queue.submit("c", "m", text)

        rep = ProgressReporter(emit, title="job", tick_s=1.0)
        rep.milestone("step one")
        time.sleep(2.6)
        rep.finish("done")
        # Submits at ~1.0s and ~2.0s — the 0.5s send never delayed
        # the next tick (blocking emit would give ~1.0s, ~2.5s).
        assert len(submits) >= 2, submits
        assert submits[0] < 1.4, submits
        assert submits[1] < 2.4, submits
        assert submits[1] - submits[0] < 1.4, submits
    finally:
        queue.stop()


def test_failed_message_is_dropped_after_three() -> None:
    """A message whose sends keep failing is dropped (not retried
    forever), and a later submit re-registers it."""
    calls: list[str] = []

    def fail_send(chat_id, message_id, item):
        calls.append(item.text)
        return False

    queue = LiveEditQueue(fail_send, min_interval_s=0.01)
    try:
        assert queue.submit("c", "m", "x") is True
        # Three failed sends, then the drop: no fourth attempt.
        deadline = time.monotonic() + 3.0
        while len(calls) < 3 and time.monotonic() < deadline:
            time.sleep(0.05)
        time.sleep(0.3)
        assert len(calls) == 3, calls
        assert queue.pending_count() == 0
        # A later submit re-registers the message.
        assert queue.submit("c", "m", "y") is True
        assert queue.flush(timeout=2.0) is True
    finally:
        queue.stop()


def test_telegram_api_reuses_one_keepalive_connection() -> None:
    """Short Bot API posts reuse one persistent connection; the
    HttpClient fallback is not touched while keep-alive works."""
    from nomorals.social.chat.telegram import TelegramBotAdapter

    created: list = []

    class _Conn:
        def __init__(self, *args, **kwargs):
            created.append(1)
            self.requests: list = []

        def request(self, method, url, body=None, headers=None):
            self.requests.append((method, url))

        def getresponse(self):
            class _Resp:
                def read(self):
                    return b'{"ok": true, "result": {}}'
            return _Resp()

        def close(self):
            pass

    class _FakeSession:
        def __init__(self):
            self.posts: list = []

        def post_json(self, url, params, timeout=None):
            self.posts.append((url, params))
            return SimpleNamespace(
                json=lambda: {"ok": True, "result": {}})

    session = _FakeSession()
    adapter = TelegramBotAdapter(token="123:abc")
    # An injected session is authoritative and bypasses
    # keep-alive by design; keep-alive is the default
    # session path, with the HttpClient leg guarded.
    adapter._api_post_httpclient = lambda *a, **k: (_ for _ in ()).throw(AssertionError("fallback must not run"))
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(http.client, "HTTPSConnection", _Conn)
    try:
        adapter._api("editMessageText", chat_id=1, message_id=2, text="a")
        adapter._api("editMessageText", chat_id=1, message_id=2, text="b")
    finally:
        monkeypatch.undo()
    # One connection built for both posts; the fallback never ran.
    assert len(created) == 1, created
    assert session.posts == []


def test_telegram_api_falls_back_when_keepalive_dies() -> None:
    """A dead keep-alive connection falls back to HttpClient instead
    of failing the edit."""
    from nomorals.social.chat.telegram import TelegramBotAdapter

    class _DeadConn:
        def __init__(self, *args, **kwargs):
            pass

        def request(self, *args, **kwargs):
            raise http.client.RemoteDisconnected("closed")

        def close(self):
            pass

    class _FakeSession:
        def __init__(self):
            self.posts: list = []

        def post_json(self, url, params, timeout=None):
            self.posts.append((url, params))
            return SimpleNamespace(
                json=lambda: {"ok": True, "result": {"message_id": 7}})

    session = _FakeSession()
    adapter = TelegramBotAdapter(token="x", session=session)
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(http.client, "HTTPSConnection", _DeadConn)
    try:
        result = adapter._api(
            "editMessageText", chat_id=1, message_id=2, text="a")
    finally:
        monkeypatch.undo()
    assert result == {"message_id": 7}
    assert len(session.posts) == 1


def test_countdown_prefers_queued_edit() -> None:
    """The countdown's edit goes through the adapter's queued verb
    when the adapter exposes it — the countdown thread must never
    wait on the network either."""
    from nomorals.agents.partner.runtime import PartnerRuntime

    sync_calls: list = []
    queued_calls: list = []

    class _Adapter:
        def queue_live_edit(self, chat, message_id, text, **kwargs):
            queued_calls.append((message_id, text))
            return True

    class _Gateway:
        def __init__(self):
            self.adapters = {"telegram": _Adapter()}

    runtime = PartnerRuntime.__new__(PartnerRuntime)
    runtime.gateway = _Gateway()
    chat = SimpleNamespace(platform="telegram")
    entry = {"chat": chat, "message_id": "9", "text": "old",
             "kind": "delete", "expires_at": 9999999999.0}
    assert runtime._edit_confirm_live(entry, "new text", []) is True
    assert queued_calls == [("9", "new text")]
    assert sync_calls == []


def test_countdown_falls_back_without_queued_verb() -> None:
    """An adapter without queue_live_edit still edits through the
    synchronous live-session seam (old adapters keep working)."""
    import nomorals.social.chat.live_session as live_session
    from nomorals.agents.partner.runtime import PartnerRuntime

    sync_calls: list = []

    class _Adapter:
        pass

    class _Gateway:
        def __init__(self):
            self.adapters = {"telegram": _Adapter()}

    runtime = PartnerRuntime.__new__(PartnerRuntime)
    runtime.gateway = _Gateway()
    chat = SimpleNamespace(platform="telegram")
    entry = {"chat": chat, "message_id": "9", "text": "old",
             "kind": "delete", "expires_at": 9999999999.0}
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(
        live_session, "edit_session_message",
        lambda adapter, chat, mid, text, **kw: sync_calls.append(
            (mid, text)) or True)
    try:
        assert runtime._edit_confirm_live(entry, "new text", []) is True
    finally:
        monkeypatch.undo()
    assert sync_calls == [("9", "new text")]


def test_rate_limited_message_is_backed_off_not_dropped() -> None:
    """A 429 stretches the interval instead of eating the message:
    two rate-limits (retry_after 0.3s) then a success — the text
    still lands, and the second attempt waits out the backoff
    instead of retrying at once."""
    from nomorals.social.chat.live_edit import LiveEditRateLimited

    attempts: list = []

    def limited_send(chat_id, message_id, item):
        attempts.append((item.text, time.monotonic()))
        if len(attempts) <= 2:
            raise LiveEditRateLimited(retry_after_s=0.3)
        return True

    queue = LiveEditQueue(limited_send, min_interval_s=0.01)
    try:
        assert queue.submit("c", "m", "x") is True
        assert queue.flush(timeout=5.0) is True
        assert [t for t, _ in attempts] == ["x", "x", "x"]
        # The backoff stretched the interval: attempt 2 waited
        # out the 0.3s retry_after instead of firing at once.
        assert attempts[1][1] - attempts[0][1] >= 0.25, attempts
        assert attempts[2][1] - attempts[1][1] >= 0.25, attempts
        assert queue.pending_count() == 0
    finally:
        queue.stop()


def test_rate_limited_message_is_not_counted_as_failure() -> None:
    """A message rate-limited forever is NEVER dropped: 429s do
    not consume the 3-failure budget, so the item stays pending
    past the point a plain-failing message would be gone."""
    from nomorals.social.chat.live_edit import LiveEditRateLimited

    attempts: list = []

    def always_limited(chat_id, message_id, item):
        attempts.append(time.monotonic())
        raise LiveEditRateLimited(retry_after_s=0.1)

    queue = LiveEditQueue(always_limited, min_interval_s=0.01)
    try:
        assert queue.submit("c", "m", "x") is True
        deadline = time.monotonic() + 3.0
        while len(attempts) < 4 and time.monotonic() < deadline:
            time.sleep(0.05)
        # Four rate-limits — past the three-failure drop point —
        # and the message is still pending, never dropped.
        assert len(attempts) >= 4, attempts
        assert queue.pending_count() == 1
    finally:
        queue.stop()


def test_telegram_live_edit_raises_rate_limited_on_429() -> None:
    """The raw-tick edit path raises LiveEditRateLimited (with
    Telegram's retry_after) on a 429 instead of sleeping in the
    sender thread like _api does — the queue owns the backoff."""
    from nomorals.social.chat.live_edit import LiveEditRateLimited
    from nomorals.social.chat.telegram import TelegramBotAdapter

    class _Conn429:
        def __init__(self, *args, **kwargs):
            pass

        def request(self, method, url, body=None, headers=None):
            pass

        def getresponse(self):
            class _Resp:
                def read(self):
                    return (b'{"ok": false, "error_code": 429, '
                            b'"description": "Too Many Requests", '
                            b'"parameters": {"retry_after": 7}}')
            return _Resp()

        def close(self):
            pass

    adapter = TelegramBotAdapter(token="123:abc")
    adapter._api_post_httpclient = lambda *a, **k: (_ for _ in ()).throw(AssertionError("HttpClient must not run here"))
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(http.client, "HTTPSConnection", _Conn429)
    try:
        item = SimpleNamespace(text="tick", buttons=None,
                               parse_mode=None)
        with pytest.raises(LiveEditRateLimited) as excinfo:
            adapter._send_live_edit("1", "2", item)
    finally:
        monkeypatch.undo()
    assert excinfo.value.retry_after_s == 7.0
