"""Devon reliability sweep: link reader + classified scheduler retry.

Item 1 (reader): a URL pasted in chat is opened and digested the same
way a document is — intake fetches it, the brain answers from the
digest, a bare link gets "what's this?" first. Item 2 (error
catcher): the scheduler's retry is classified — a retryable failure
(database locked, timeout, rate limit) earns a retry even when the
job never configured one, while a non-retryable failure (code bug,
validation, declared failure) never retries. Item 3 (DB agent) is
covered in tests/test_write_agents.py (inline restart + guard trip).

The link fixtures are a LOCAL HTTP server on 127.0.0.1 — the real
fetch path, no network.
"""

from __future__ import annotations

import contextlib
import http.server
import json
import random
import sqlite3
import threading
import unittest
from types import SimpleNamespace
from typing import Any

from nomorals.agents.partner.brain import PartnerBrain
from nomorals.agents.partner.chat_links import (
    ChatLinkError,
    digest_link,
    find_links,
    open_chat_link,
)
from nomorals.agents.partner.runtime import PartnerRuntime
from nomorals.agents.scheduler import Scheduler, _DeclaredFailure
from nomorals.social.chat.base import ChatKind, ChatMessage, ChatRef

_PAGE = """<html><head><title>Test Page About Farming</title></head><body>
<h1>Test Page About Farming</h1>
<p>Small farmers in Nigeria adapt to changing rain by planting early
maturing varieties and storing grain in dry raised stores for the
lean season ahead.</p>
<p>Trade rules shape what food costs in the market, and a bad harvest
in one region can raise prices for everyone within a few weeks.</p>
</body></html>"""


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - stdlib name
        if self.path == "/missing":
            self.send_response(404)
            self.end_headers()
            return
        body = _PAGE.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # noqa: D102 - silence the server
        pass


def _serve() -> tuple[http.server.ThreadingHTTPServer, str]:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def _msg(*, text: str = "",
         chat_key: str = "whatsapp:2348012345678") -> ChatMessage:
    platform, _, chat_id = chat_key.partition(":")
    return ChatMessage(
        chat=ChatRef(platform=platform, chat_id=chat_id,
                     kind=ChatKind.DM),
        incoming=True, text=text, sender="Charles",
        sender_id=chat_id, media=[], meta={})


def _runtime() -> Any:
    rt = PartnerRuntime.__new__(PartnerRuntime)
    rt.context = SimpleNamespace(extras={})
    return rt


def _brain(extras: dict | None = None) -> Any:
    brain = PartnerBrain.__new__(PartnerBrain)
    brain.context = SimpleNamespace(tools=None,
                                    extras=dict(extras or {}))
    brain._last_stt_failure_reason = ""
    return brain


class FindLinksTest(unittest.TestCase):
    def test_extracts_urls_and_strips_sentence_punctuation(self) -> None:
        found = find_links(
            "read this https://example.com/a-b, and this one "
            "http://example.org/x.")
        self.assertEqual(found, ["https://example.com/a-b",
                                 "http://example.org/x"])

    def test_dedupes_and_ignores_non_urls(self) -> None:
        found = find_links(
            "https://example.com/a https://example.com/a just text")
        self.assertEqual(found, ["https://example.com/a"])

    def test_no_links(self) -> None:
        self.assertEqual(find_links("hello there"), [])


class OpenChatLinkTest(unittest.TestCase):
    def test_reads_local_page_with_digest(self) -> None:
        server, base = _serve()
        try:
            opened = open_chat_link(url=base + "/page")
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(opened.title, "Test Page About Farming")
        self.assertIn("Small farmers", opened.text)
        self.assertIn("Test Page About Farming", opened.digest)
        self.assertIn("It says:", opened.digest)
        # A digest, not a dump: the full text is longer than the digest.
        self.assertLess(len(opened.digest), len(opened.text))

    def test_digest_is_a_digest_not_a_dump(self) -> None:
        digest = digest_link("https://example.com/p", "A Title",
                             "First substantial paragraph about farming "
                             "and rain and grain stores for the season.\n"
                             "Second substantial paragraph about trade "
                             "rules and food prices in the market.")
        self.assertIn("A Title", digest)
        self.assertIn("It says:", digest)
        self.assertLess(len(digest), 1200)

    def test_document_url_refused_honestly(self) -> None:
        with self.assertRaises(ChatLinkError) as cm:
            open_chat_link(url="https://example.com/report.pdf")
        self.assertIn("document", str(cm.exception))

    def test_missing_page_is_honest(self) -> None:
        server, base = _serve()
        try:
            with self.assertRaises(ChatLinkError) as cm:
                open_chat_link(url=base + "/missing")
        finally:
            server.shutdown()
            server.server_close()
        self.assertIn("404", str(cm.exception))

    def test_unreachable_host_is_honest(self) -> None:
        # A port nothing listens on: connection refused, fast.
        import socket

        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        with self.assertRaises(ChatLinkError) as cm:
            open_chat_link(url=f"http://127.0.0.1:{port}/")
        self.assertIn("couldn't open", str(cm.exception))


class LinkIntakeTest(unittest.TestCase):
    def test_link_opens_and_stays_open_for_follow_ups(self) -> None:
        server, base = _serve()
        try:
            rt = _runtime()
            url = base + "/page"
            rt._open_chat_link_for(_msg(text=f"read this {url}"))
            self.assertIn("open_link", rt.context.extras)
            self.assertEqual(rt.context.extras["open_link"]["url"], url)
            self.assertIn("whatsapp:2348012345678", rt._open_chat_links)
            # Follow-up, no new link: the open link is re-set.
            rt.context.extras.clear()
            rt._open_chat_link_for(_msg(text="what does it say?"))
            self.assertEqual(rt.context.extras["open_link"]["url"], url)
        finally:
            server.shutdown()
            server.server_close()

    def test_slash_led_message_skips_the_link_reader(self) -> None:
        server, base = _serve()
        try:
            rt = _runtime()
            rt._open_chat_link_for(_msg(text=f"/scan {base}/page"))
            self.assertNotIn("open_link", rt.context.extras)
            self.assertNotIn("link_error", rt.context.extras)
        finally:
            server.shutdown()
            server.server_close()

    def test_unopenable_link_stamps_honest_error(self) -> None:
        rt = _runtime()
        rt._open_chat_link_for(
            _msg(text="read this https://example.com/report.pdf"))
        self.assertNotIn("open_link", rt.context.extras)
        self.assertIn("link_error", rt.context.extras)
        self.assertIn("document",
                      rt.context.extras["link_error"]["reason"])


class LinkBrainTest(unittest.TestCase):
    def _opened(self, base: str) -> dict[str, Any]:
        return open_chat_link(url=base + "/page").to_note_dict()

    def test_bare_link_asks_first_not_summary(self) -> None:
        server, base = _serve()
        try:
            brain = _brain({"open_link": self._opened(base)})
            note = brain._link_note(
                brain.context.extras["open_link"],
                _msg(text=f"{base}/page"))
        finally:
            server.shutdown()
            server.server_close()
        assert note is not None
        self.assertIn("ask what's this first", note)
        self.assertNotIn("Small farmers", note)

    def test_link_with_question_serves_digest(self) -> None:
        server, base = _serve()
        try:
            brain = _brain({"open_link": self._opened(base)})
            note = brain._link_note(
                brain.context.extras["open_link"],
                _msg(text=f"what does {base}/page say?"))
        finally:
            server.shutdown()
            server.server_close()
        assert note is not None
        self.assertIn("Small farmers", note)

    def test_no_model_serves_the_digest(self) -> None:
        server, base = _serve()
        try:
            brain = _brain({"open_link": self._opened(base)})
            parts = brain._no_model_link_parts(
                _msg(text=f"what does {base}/page say?"))
        finally:
            server.shutdown()
            server.server_close()
        assert parts is not None
        self.assertIn("Small farmers", "\n".join(parts))

    def test_no_model_asks_first_on_bare_link(self) -> None:
        server, base = _serve()
        try:
            brain = _brain({"open_link": self._opened(base)})
            parts = brain._no_model_link_parts(
                _msg(text=f"{base}/page"))
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(parts, ["What's this?"])

    def test_no_model_serves_the_open_error(self) -> None:
        brain = _brain({"link_error": {
            "url": "https://example.com/x",
            "reason": "answered with status 404"}})
        parts = brain._no_model_link_parts(_msg(text="what is it?"))
        assert parts is not None
        self.assertIn("couldn't open", parts[0])

    def test_no_link_no_parts(self) -> None:
        brain = _brain({})
        self.assertIsNone(
            brain._no_model_link_parts(_msg(text="hello")))


class _BoomDB:
    """DB whose query raises; execute/transaction are no-ops."""

    def query(self, *args, **kwargs):
        raise RuntimeError("db down")

    def query_one(self, *args, **kwargs):
        return None

    def execute(self, *args, **kwargs):
        return None

    def transaction(self):
        return contextlib.nullcontext()


def _sched(db=None, **kw):
    s = Scheduler.__new__(Scheduler)
    s.db = db
    s.context = SimpleNamespace()
    s.notifier = SimpleNamespace()
    s._lock = threading.Lock()
    s._active = set()
    s._deferrals = {}
    s._abandoned = {}
    s._last_guard_timeout = None
    s._last_run_failure = None
    s._tick_errors = 0
    s._last_tick_at = None
    s._started_at = None
    s._thread = None
    s.tick_seconds = 20.0
    s.redeliver_interval = 120.0
    s._last_redeliver_at = 1e18
    s._running_jobs = 0
    # Payload start-gate state (2026-12-08 OOM incident): _execute
    # reserves a payload slot before the worker thread starts, so a
    # __new__-built scheduler needs the same fields __init__ sets.
    s.max_concurrent = 2
    s._payload_in_flight = 0
    s._payload_start_lock = threading.Lock()
    s._max_total_abandoned = 2
    s.wall_seconds = 300.0
    s._rng = random.Random(0)
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def _tool_row(job_id: str = "j1", name: str = "job1", **extra):
    row = {"id": job_id, "name": name, "payload_kind": "tool",
           "payload": json.dumps({"tool": "x", "args": {}}),
           "max_retries": 0, "retry_count": 0, "last_result": "",
           "run_timeout_s": 0}
    row.update(extra)
    return row


def _executing_sched(row, **kw):
    """A scheduler whose _execute tail is stubbed (db, ledger, bus)."""
    s = _sched(_BoomDB(), **kw)
    published: dict[str, Any] = {}

    def _publish(*args, **kwargs):
        published["args"] = args
        published["kwargs"] = kwargs
        return {"delivered": True}

    s.notifier = SimpleNamespace(publish=_publish)
    s._next_after_run = lambda r, now: (None, True)
    s._record_run = lambda *a, **k: None
    s._ledger = lambda *a, **k: None
    s._emit_bus = lambda *a, **k: None
    s._published = published
    return s


class SchedulerRetryClassificationTest(unittest.TestCase):
    def test_locked_failure_is_retryable(self) -> None:
        s = _sched()
        s._run_tool_report = lambda *a, **k: (_ for _ in ()).throw(
            sqlite3.OperationalError("database is locked"))
        ok, _summary, _t, _d, _doc, _sil = s._run_payload_guarded(
            _tool_row(), 0)
        self.assertFalse(ok)
        self.assertEqual(s._last_run_failure,
                         {"retryable": True, "category": "database"})

    def test_retryable_failure_respects_max_retries_zero(self) -> None:
        # Configured policy is honoured: max_retries=0 means no retry
        # even for a classified-transient failure, unless the job
        # explicitly opts into retry_floor.
        s = _executing_sched(_tool_row())
        s._run_tool_report = lambda *a, **k: (_ for _ in ()).throw(
            sqlite3.OperationalError("database is locked"))
        out = s._execute(_tool_row())
        self.assertFalse(out["ok"])
        self.assertFalse(out["will_retry"])
        self.assertEqual(out["retry_count"], 0)

    def test_retryable_failure_retry_floor_opt_in(self) -> None:
        s = _executing_sched(_tool_row(retry_floor=1))
        s._run_tool_report = lambda *a, **k: (_ for _ in ()).throw(
            sqlite3.OperationalError("database is locked"))
        out = s._execute(_tool_row(retry_floor=1))
        self.assertFalse(out["ok"])
        self.assertTrue(out["will_retry"])
        self.assertEqual(out["retry_count"], 1)
        self.assertIn("retry 1/1", out["result"])

    def test_timeout_is_retryable(self) -> None:
        s = _sched()

        def _hang(*args, **kwargs):
            import time as _time
            _time.sleep(2.0)
            return "late", None, None

        s._run_tool_report = _hang
        ok, _summary, timed_out, _d, _doc, _sil = s._run_payload_guarded(
            _tool_row(), 0.5)
        self.assertFalse(ok)
        self.assertTrue(timed_out)
        self.assertEqual(s._last_run_failure,
                         {"retryable": True, "category": "timeout"})

    def test_validation_failure_never_retries_even_with_max_retries(self) -> None:
        s = _executing_sched(_tool_row(max_retries=3))
        s._run_tool_report = lambda *a, **k: (_ for _ in ()).throw(
            ValueError("bad args"))
        out = s._execute(_tool_row(max_retries=3))
        self.assertFalse(out["ok"])
        self.assertFalse(out["will_retry"])
        self.assertEqual(out["retry_count"], 0)
        self.assertNotIn("(retry", out["result"])

    def test_declared_failure_never_retries(self) -> None:
        s = _executing_sched(_tool_row(max_retries=3))
        s._run_tool_report = lambda *a, **k: (_ for _ in ()).throw(
            _DeclaredFailure("tool x failed: empty"))
        out = s._execute(_tool_row(max_retries=3))
        self.assertFalse(out["ok"])
        self.assertFalse(out["will_retry"])
        self.assertEqual(out["retry_count"], 0)

    def test_unknown_failure_has_no_verdict(self) -> None:
        s = _sched()
        s._run_tool_report = lambda *a, **k: (_ for _ in ()).throw(
            RuntimeError("tool t failed: boom"))
        ok, _summary, _t, _d, _doc, _sil = s._run_payload_guarded(
            _tool_row(), 0)
        self.assertFalse(ok)
        self.assertEqual(s._last_run_failure,
                         {"retryable": None, "category": "unknown"})

    def test_unknown_failure_follows_old_policy_when_configured(self) -> None:
        # An unclassified failure keeps the old policy exactly: it
        # retries up to the configured max (the scheduler's own
        # exponential-backoff test pins this) — the fix only stops
        # retrying failures KNOWN to be unfixable by a retry.
        s = _executing_sched(_tool_row(max_retries=2))
        s._run_tool_report = lambda *a, **k: (_ for _ in ()).throw(
            RuntimeError("tool t failed: boom"))
        out = s._execute(_tool_row(max_retries=2))
        self.assertFalse(out["ok"])
        self.assertTrue(out["will_retry"])
        self.assertIn("retry 1/2", out["result"])

    def test_unknown_failure_gets_no_floor_when_unconfigured(self) -> None:
        # Unknown, unconfigured: no floor — configured policy wins.
        s = _executing_sched(_tool_row())
        s._run_tool_report = lambda *a, **k: (_ for _ in ()).throw(
            RuntimeError("tool t failed: boom"))
        out = s._execute(_tool_row())
        self.assertFalse(out["ok"])
        self.assertFalse(out["will_retry"])
        self.assertEqual(out["retry_count"], 0)

    def test_retryable_failure_uses_configured_max_when_bigger(self) -> None:
        s = _executing_sched(_tool_row(max_retries=3))
        s._run_tool_report = lambda *a, **k: (_ for _ in ()).throw(
            sqlite3.OperationalError("database is locked"))
        out = s._execute(_tool_row(max_retries=3))
        self.assertTrue(out["will_retry"])
        self.assertIn("retry 1/3", out["result"])


if __name__ == "__main__":
    unittest.main()
