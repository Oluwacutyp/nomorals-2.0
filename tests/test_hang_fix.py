"""Hang-fix regression tests (2026-12-13).

Proves the four silent-hang mechanisms from docs/HANG_DIAGNOSIS.md
are fixed, by running the code — not by reading it:

* a chat-pool worker wedged on one message no longer silences the
  bot: the pump watchdog stack-dumps the stuck pump and spawns a
  replacement, and a fully starved pool is rescued the same way;
* an adapter whose run() returns cleanly (Telethon disconnect)
  restarts instead of dying silently, under the crash budget;
* adapter liveness is activity-based, not thread-alive;
* profile-photo downloads are bounded;
* a wedged canonical-scheduler tick is reported with the stuck job + stack;
* the gateway / incidents / error-intelligence slow leaks are bounded.
"""

from __future__ import annotations

import http.server
import importlib.util
import json
import os
import random
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nomorals.agents.partner_runtime import PartnerBrain, PartnerRuntime
from nomorals.core import incidents as incidents_mod
from nomorals.core.error_intelligence import ErrorIntelligence
from nomorals.core.http import HttpClient
from nomorals.agents.scheduler import Scheduler as UserScheduler
from nomorals.social.chat.base import (
    ChatAdapter,
    ChatKind,
    ChatMessage,
    ChatRef,
    SendResult,
)
from nomorals.social.chat.gateway import ChatGateway
from nomorals.social.chat.telegram import TelegramAdapter, TelegramBotAdapter
from nomorals.storage.db import Database
from tests.test_partner_runtime import (
    FakeAdapter,
    FakeRouter,
    _make_context,
    _wait,
)


# ── helpers ──────────────────────────────────────────────────────────────
def _load_run_chat_bot():
    path = Path(__file__).resolve().parent.parent / "scripts" / "run_chat_bot.py"
    spec = importlib.util.spec_from_file_location("run_chat_bot_hangfix", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _chat(platform: str = "local", chat_id: str = "console",
          kind: ChatKind = ChatKind.DM) -> ChatRef:
    return ChatRef(platform=platform, chat_id=chat_id, kind=kind, peer="you")


def _msg(chat: ChatRef, text: str, message_id: str = "") -> ChatMessage:
    return ChatMessage(chat=chat, incoming=True, text=text, sender="you",
                       message_id=message_id or f"m-{text[:8]}-{time.time_ns()}")


# ── 1. clean-return adapter restart ──────────────────────────────────────
class _FlappingAdapter(ChatAdapter):
    """run() returns immediately: a clean disconnect, every time."""

    def __init__(self) -> None:
        super().__init__(media_dir=tempfile.mkdtemp(prefix="nm-hangfix-"))
        self.runs = 0

    def run(self, handler) -> None:
        self.runs += 1
        return  # clean return: connection lost, not a stop

    def send(self, chat, text, **kw) -> SendResult:
        return SendResult(ok=True, platform=self.name, message_id="m1")


class _BlockingAdapter(ChatAdapter):
    """run() blocks until stopped: the well-behaved adapter."""

    def __init__(self) -> None:
        super().__init__(media_dir=tempfile.mkdtemp(prefix="nm-hangfix-"))

    def run(self, handler) -> None:
        while not self.stopped:
            time.sleep(0.01)

    def send(self, chat, text, **kw) -> SendResult:
        return SendResult(ok=True, platform=self.name, message_id="m1")


class AdapterCleanReturnTest(unittest.TestCase):
    def test_clean_return_restarts_under_budget_then_gives_up(self):
        adapter = _FlappingAdapter()
        # Tiny budget so the test runs in ~1s, not minutes.
        adapter.RESTART_INITIAL_DELAY_S = 0.01
        adapter.RESTART_MAX_DELAY_S = 0.05
        adapter.RESTART_MAX_CRASHES = 3
        self.assertTrue(adapter.start(lambda m: None))
        try:
            self.assertTrue(
                _wait(lambda: adapter._gave_up, timeout=5.0),
                "adapter that keeps returning cleanly must give up loudly")
            self.assertTrue(adapter.stopped)
            self.assertGreaterEqual(adapter.runs, 3)
        finally:
            adapter.stop()

    def test_clean_stop_does_not_restart(self):
        adapter = _BlockingAdapter()
        adapter.RESTART_INITIAL_DELAY_S = 0.01
        adapter.RESTART_MAX_DELAY_S = 0.05
        self.assertTrue(adapter.start(lambda m: None))
        try:
            time.sleep(0.2)
            adapter.stop()
            self.assertTrue(_wait(lambda: not (
                adapter._thread is not None
                and adapter._thread.is_alive()), timeout=5.0))
            self.assertFalse(adapter._gave_up)
        finally:
            adapter.stop()

    def test_base_liveness_is_thread_alive(self):
        adapter = _BlockingAdapter()
        ok, _ = adapter.liveness()
        self.assertFalse(ok)  # never started: no thread
        adapter.start(lambda m: None)
        try:
            ok, detail = adapter.liveness()
            self.assertTrue(ok, detail)
        finally:
            adapter.stop()


# ── 2. activity-based adapter liveness ───────────────────────────────────
class TelegramLivenessTest(unittest.TestCase):
    def test_bot_adapter_poll_staleness(self):
        adapter = TelegramBotAdapter(token="123456:FAKE-TOKEN-FOR-TEST")
        # Simulate a running adapter thread (no network in this test).
        adapter._thread = threading.current_thread()
        # No poll yet: not a failure (boot just started).
        ok, _ = adapter.liveness()
        self.assertTrue(ok)
        adapter._last_poll_ok_at = time.time()
        ok, _ = adapter.liveness()
        self.assertTrue(ok)
        adapter._last_poll_ok_at = time.time() - 3600.0
        ok, detail = adapter.liveness()
        self.assertFalse(ok)
        self.assertIn("poll", detail)
        self.assertIsNotNone(adapter.health().get("last_poll_ok_age_s"))

    def test_userbot_client_disconnected(self):
        adapter = TelegramAdapter(api_id=1, api_hash="fake")
        # Simulate a running adapter thread (no network in this test).
        adapter._thread = threading.current_thread()
        ok, _ = adapter.liveness()
        self.assertTrue(ok)  # no client yet: connecting

        class _Dead:
            def is_connected(self):
                return False

        adapter._client = _Dead()
        ok, detail = adapter.liveness()
        self.assertFalse(ok)
        self.assertIn("disconnected", detail)

        class _Live:
            def is_connected(self):
                return True

        adapter._client = _Live()
        ok, _ = adapter.liveness()
        self.assertTrue(ok)


class KernelAdapterHealthTest(unittest.TestCase):
    def test_adapter_health_uses_liveness(self):
        mod = _load_run_chat_bot()

        class _LivenessAdapter:
            def liveness(self):
                return False, "last successful poll 999s ago"

        ok, detail = mod._adapter_health(_LivenessAdapter())
        self.assertFalse(ok)
        self.assertIn("poll", detail)

        class _LegacyAdapter:
            def health(self):
                return {"running": True}

        ok, _ = mod._adapter_health(_LegacyAdapter())
        self.assertTrue(ok)


# ── 3. pump watchdog: stuck pump + starved pool ──────────────────────────
class PumpWatchdogTest(unittest.TestCase):
    def setUp(self) -> None:
        self.context, self.tmp = _make_context()
        self.context.router = FakeRouter()
        self.adapter = FakeAdapter("local")
        self.gateway = ChatGateway({"local": self.adapter}, db=self.context.db)
        self.runtime = PartnerRuntime(self.context, gateway=self.gateway)
        self.runtime.brain.presence_rng = random.Random(34)
        # Stall threshold for the test: real turns in this env take
        # ~1s (brain pipeline + mock provider), so 0.6s would flag
        # legitimate turns as stuck. 2s keeps the test fast while
        # staying above normal turn latency.
        self.runtime._pump_stall_s = 2.0
        self.runtime._pump_watchdog_interval_s = 0.05
        self._block = threading.Event()
        self._orig_process_inner = self.runtime._process_inner
        self._blocked_keys: set[str] = set()
        self._wedged_once: set[str] = set()
        runtime = self.runtime
        orig = self._orig_process_inner

        def _guarded(message, _orig=orig, _runtime=runtime, **kw):
            # Wedge ONE turn per chat: the first message to a blocked
            # chat blocks until the test releases it; later messages
            # to the same chat must flow (that is what the watchdog
            # rescue proves). Blocking every message to the chat
            # would wedge the replacement pump too. **kw carries the
            # production _process_inner contract (_coalesce_hold) —
            # a double that drops it TypeErrors before the body and
            # every group turn silently fails (wave-31 suite).
            key = message.chat.key
            if key in self._blocked_keys and key not in self._wedged_once:
                self._wedged_once.add(key)
                # Wedged turn: never returns until the test releases it.
                self._block.wait(timeout=30.0)
            return _orig(message, **kw)

        self.runtime._process_inner = _guarded  # type: ignore[method-assign]
        self.runtime.start()
        self.assertTrue(self.adapter.wait_started())

    def tearDown(self) -> None:
        self._block.set()
        try:
            self.runtime.stop()
        except Exception:  # noqa: BLE001 - best-effort teardown
            pass
        self.context.close()
        self.tmp.cleanup()

    def test_stuck_pump_is_replaced_and_chat_recovers(self):
        # Group chats (groups never ride the owner pool, so these
        # deterministically use the main pool) with a mention — a
        # group stays quiet without one (see
        # test_partner_runtime.test_mention_rules).
        chat_a = _chat(chat_id="group-a", kind=ChatKind.GROUP)
        chat_b = _chat(chat_id="group-b", kind=ChatKind.GROUP)
        self._blocked_keys.add(chat_a.key)
        sent_before = len(self.adapter.sent)
        # First message to A wedges its pump.
        self.runtime.on_message(_msg(chat_a, "wren, first to a"))
        # B must still answer while A is wedged.
        self.runtime.on_message(_msg(chat_b, "wren, hello from b"))
        self.assertTrue(
            _wait(lambda: len(self.adapter.sent) > sent_before, timeout=10.0),
            "other chats must keep replying while one pump is stuck")
        # The watchdog must flag the stuck pump in the failure
        # ledger — with the stuck thread's stack, the "what was
        # stuck, where" the system never had. (The runtime journals
        # via nomorals.agents.partner.failures, not the console
        # ledger.)
        from nomorals.agents.partner.failures import recent_failures

        self.assertTrue(
            _wait(lambda: any(
                f.site == "runtime.PartnerRuntime.pump_watchdog"
                and "group-a" in f.message
                for f in recent_failures(limit=50)),
                timeout=10.0),
            "watchdog must journal the stuck pump with its stack")
        # …and a second message to A must be served by the
        # replacement pump while the first turn is still wedged.
        sent_mid = len(self.adapter.sent)
        self.runtime.on_message(_msg(chat_a, "wren, second to a"))
        self.assertTrue(
            _wait(lambda: len(self.adapter.sent) > sent_mid, timeout=10.0),
            "replacement pump must serve the wedged chat")
        # Release the wedge: the first turn completes and replies too.
        self._block.set()
        self.assertTrue(
            _wait(lambda: len(self.adapter.sent) > sent_mid + 1, timeout=10.0),
            "wedged turn must complete once released")

    def test_starved_pool_is_rescued(self):
        workers = self.runtime._pool._max_workers
        chats = [_chat(chat_id=f"group-{i}", kind=ChatKind.GROUP)
                 for i in range(workers)]
        for chat in chats:
            self._blocked_keys.add(chat.key)
        sent_before = len(self.adapter.sent)
        for i, chat in enumerate(chats):
            self.runtime.on_message(_msg(chat, f"wren, wedge {i}"))
        # Every pool worker is now wedged. A fresh chat must still be
        # rescued by the watchdog (queued-pump path), not queued forever.
        fresh = _chat(chat_id="group-fresh", kind=ChatKind.GROUP)
        self.runtime.on_message(_msg(fresh, "wren, fresh chat here"))
        self.assertTrue(
            _wait(lambda: len(self.adapter.sent) > sent_before, timeout=10.0),
            "watchdog must rescue a chat queued behind a starved pool")
        self._block.set()


# ── 4. bounded photo download ────────────────────────────────────────────
class _SlowHandler(http.server.BaseHTTPRequestHandler):
    delay = 5.0
    body = b"fake-jpeg-bytes"

    def do_GET(self):
        time.sleep(self.delay)
        data = self.body
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class PhotoDownloadTest(unittest.TestCase):
    def setUp(self):
        self.server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), _SlowHandler)
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]
        # HttpClient refuses loopback by default (SSRF guard); the
        # test server IS loopback, so allow it here — production
        # photo URLs are public CDN hosts.
        self._real_client = HttpClient
        real = HttpClient

        class _LoopbackClient(real):
            def __init__(self, *a, **kw):
                kw["allow_private_ips"] = True
                super().__init__(*a, **kw)

        patcher = patch("nomorals.core.http.HttpClient", _LoopbackClient)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.server.server_close)

    def test_stalled_server_is_bounded(self):
        from nomorals.agents.partner.runtime_group import _download_photo

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "pfp.jpg")
            started = time.monotonic()
            ok = _download_photo(
                f"http://127.0.0.1:{self.port}/slow.jpg", path,
                timeout_s=0.5)
            elapsed = time.monotonic() - started
            self.assertFalse(ok, "a stalled photo fetch must fail, not hang")
            # 5s server delay vs 0.5s socket timeout.
            self.assertLess(elapsed, 4.0,
                            f"download took {elapsed:.1f}s — unbounded?")

    def test_fast_server_downloads(self):
        from nomorals.agents.partner.runtime_group import _download_photo

        _SlowHandler.delay = 0.0
        try:
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "pfp.jpg")
                ok = _download_photo(
                    f"http://127.0.0.1:{self.port}/fast.jpg", path,
                    timeout_s=5.0)
                self.assertTrue(ok)
                self.assertEqual(Path(path).read_bytes(), b"fake-jpeg-bytes")
        finally:
            _SlowHandler.delay = 5.0


# ── 5. canonical-scheduler tick-stall watchdog ───────────────────────────
class TickStallWatchdogTest(unittest.TestCase):
    def _bare_sched(self):
        sched = UserScheduler.__new__(UserScheduler)
        sched._tick_started_at = None
        sched._tick_job = None
        sched._tick_stall_reported_at = None
        sched._tick_stall_s = 0.5
        sched._worker_thread = threading.current_thread()
        return sched

    def test_stalled_tick_is_reported_once_with_stack(self):
        sched = self._bare_sched()
        sched._tick_started_at = time.time() - 10.0
        sched._tick_job = "cron:stuck-job"
        seen: list[str] = []
        with patch("nomorals.agents.scheduler.record_failure",
                   side_effect=lambda site, exc: seen.append(
                       f"{site}:{exc}")):
            sched._tick_watchdog_once()
            sched._tick_watchdog_once()  # same episode: no second report
        self.assertEqual(len(seen), 1, f"expected one report, got {seen}")
        self.assertIn("scheduler.tick_stall", seen[0])
        self.assertIn("cron:stuck-job", seen[0])

    def test_fresh_tick_is_not_reported(self):
        sched = self._bare_sched()
        sched._tick_started_at = time.time()
        sched._tick_job = "cron:fine"
        seen: list[str] = []
        with patch("nomorals.agents.scheduler.record_failure",
                   side_effect=lambda site, exc: seen.append(site)):
            sched._tick_watchdog_once()
        self.assertEqual(seen, [])

    def test_watchdog_thread_starts_and_stops(self):
        from types import SimpleNamespace

        db = Database(":memory:")
        db.migrate()
        ctx = SimpleNamespace(
            db=db, settings=SimpleNamespace(), extras={},
            tools=SimpleNamespace(call=lambda *a, **k: None))
        sched = UserScheduler(ctx)
        sched._tick_stall_s = 60.0
        try:
            sched.start(catch_up=False)
            self.assertTrue(
                _wait(lambda: sched._tick_watchdog_thread is not None
                      and sched._tick_watchdog_thread.is_alive(),
                      timeout=5.0),
                "tick watchdog thread must start with the scheduler")
            health = sched.health()
            self.assertIn("tick_job", health)
            self.assertIn("tick_stall_s", health)
        finally:
            sched.stop(timeout=5.0)
            db.close() if hasattr(db, "close") else None


# ── 6. leak bounds ───────────────────────────────────────────────────────
class GatewayPruneTest(unittest.TestCase):
    def test_idle_chat_locks_are_pruned(self):
        gateway = ChatGateway({"local": FakeAdapter("local")}, db=None)
        now = time.time()
        for i in range(1005):
            chat = _chat(chat_id=f"chat-{i}")
            gateway._lock_for(chat)
            if i % 2 == 0:
                gateway._chat_lock_seen_at[chat.key] = now - 90000.0
            else:
                gateway._chat_lock_seen_at[chat.key] = now
        gateway._prune_windows(now)
        remaining = set(gateway._chat_locks)
        self.assertLess(len(remaining), 1005)
        # Recently-used locks survive; idle ones are gone.
        self.assertIn(_chat(chat_id="chat-1").key, remaining)
        self.assertNotIn(_chat(chat_id="chat-0").key, remaining)


class IncidentsPruneTest(unittest.TestCase):
    def test_old_rows_are_pruned(self):
        journal = incidents_mod.IncidentJournal(":memory:")
        now = time.time()
        journal.record_incident(RuntimeError("old one"), ts=now - 100 * 86400)
        journal.record_incident(RuntimeError("new one"), ts=now)
        removed = journal.prune()
        self.assertEqual(removed, 1)
        rows = journal._db.execute(
            "SELECT message FROM incidents").fetchall()
        self.assertEqual([r["message"] for r in rows], ["new one"])

    def test_heartbeat_prunes_at_most_once_a_day(self):
        journal = incidents_mod.IncidentJournal(":memory:")
        now = time.time()
        journal.record_incident(RuntimeError("old one"), ts=now - 100 * 86400)
        journal.record_heartbeat("scheduler", ok=True, ts=now)
        rows = journal._db.execute(
            "SELECT COUNT(*) AS n FROM incidents").fetchone()["n"]
        self.assertEqual(rows, 1)  # old row pruned, heartbeat row kept
        journal.record_heartbeat("scheduler", ok=True, ts=now + 60)
        rows = journal._db.execute(
            "SELECT COUNT(*) AS n FROM incidents").fetchone()["n"]
        self.assertEqual(rows, 2)  # second heartbeat within the day: no re-prune


class ErrorIntelligenceBreadcrumbsTest(unittest.TestCase):
    def test_breadcrumbs_bounded_by_default(self):
        ei = ErrorIntelligence()
        for i in range(250):
            ei.add_breadcrumb(f"crumb {i}")
        self.assertEqual(len(ei._breadcrumbs), 200)

    def test_breadcrumbs_unlimited_when_env_says_so(self):
        with patch.dict(os.environ,
                        {"NM_CORE_ERROR_INTELLIGENCE_BREADCRUMBS_KEPT": "0"}):
            ei = ErrorIntelligence()
            for i in range(250):
                ei.add_breadcrumb(f"crumb {i}")
            self.assertEqual(len(ei._breadcrumbs), 250)


class GroupActorWatchdogTest(unittest.TestCase):
    """Wave-31: group-lane turns bypass the pump watchdog, so the
    group actor department carries its own — a wedged turn is
    stack-dumped via on_stuck and the mailbox handed to a
    replacement drainer; the group keeps answering."""

    def test_wedged_group_actor_is_rescued(self):
        from nomorals.agents.partner.group_runtime import GroupTurnRuntime

        stuck: list = []
        runtime = GroupTurnRuntime(
            stall_s=0.3, watchdog_interval_s=0.05,
            on_stuck=lambda key, detail, stack: stuck.append(
                (key, detail, stack)))
        block = threading.Event()
        served: list = []

        def handler(message):
            if "wedge" in message.text:
                block.wait(timeout=30.0)
            served.append(message.text)
            return "ok"

        chat = _chat(chat_id="group-wedged", kind=ChatKind.GROUP)
        try:
            runtime.submit(_msg(chat, "wedge this turn"), handler)
            runtime.submit(_msg(chat, "second turn"), handler)
            self.assertTrue(
                _wait(lambda: "second turn" in served, timeout=10.0),
                "replacement drainer must serve the wedged group")
            self.assertTrue(stuck, "watchdog must journal the rescue")
            self.assertIn("group-wedged", stuck[0][1])
            self.assertIn("block.wait", stuck[0][2])
            self.assertEqual(runtime.stats()["stats"]["rescued"], 1)
        finally:
            block.set()
            runtime.shutdown(wait=False)


if __name__ == "__main__":
    unittest.main()
