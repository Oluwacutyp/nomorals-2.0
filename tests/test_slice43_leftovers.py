"""Slice 43 — the leftovers from slice 42, proven per item.

Each test pins the fix (or the adjudication) for one leftover:

* (a) kind census: game/league + game/jam genuinely reach the brain
  through the engine construction (the slice-12 quiz/reclaim chain),
  measured live with the walker itself.
* (b) registrar no-churn: price-watch ensure_schedule returns the
  same job id on the second call (canonical spec comparison, not a
  string == against the bare cron expression), a stale spec is still
  replaced exactly once, and the guardrails registrar registers the
  canonical marketing job with no churn on any of the three
  marketing jobs (including the every-15m send drain, whose stored
  spec is bare seconds).
* (c) routine prune vs retention-0: with no retention set the prune
  tick correctly removes nothing (0 = keep forever is the pinned
  opt-in default); the routine tests pin the exemption with an
  explicit retention.
* (d) grouped listing treats capability "none" as public (the
  schemas()/call/explain paths already do); the stream health
  check goes through the shared http_urlopen seam and still works
  against the loopback stream server; a minimally-constructed
  Telegram adapter answers "" for the origin instead of raising.
"""

from __future__ import annotations

import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

from nomorals.agents.scheduler import Scheduler
from nomorals.browser.snapshot import (
    Snapshot,
    SnapshotStore,
    prune,
    set_retention,
)
from nomorals.core.policy import CapabilitySet
from nomorals.storage.db import Database
from nomorals.tools.registry import ToolRegistry, _fn_model_backed


def _sched():
    db = Database(":memory:")
    db.migrate()
    ctx = SimpleNamespace(
        db=db, settings=SimpleNamespace(), extras={},
        tools=SimpleNamespace(
            call=lambda tool, capabilities=None, **a: SimpleNamespace(
                ok=True, value="ok", error=None)))
    sched = Scheduler(ctx, min_interval_s=0, retry_delay_floor_s=0)
    sched.notifier.publish = lambda *a, **k: {"delivered": True}
    return sched, db


def _by_name(sched, name):
    return [j for j in sched.list_jobs() if j["name"] == name]


class RegistrarNoChurnTests(unittest.TestCase):
    def test_price_watch_second_ensure_same_id(self):
        from nomorals.travel.watchers import ensure_schedule

        sched, _ = _sched()
        self.assertTrue(ensure_schedule(sched))
        first = _by_name(sched, "price watch")
        self.assertEqual(len(first), 1)
        self.assertTrue(ensure_schedule(sched))
        second = _by_name(sched, "price watch")
        self.assertEqual(len(second), 1)
        self.assertEqual(second[0]["id"], first[0]["id"])

    def test_price_watch_stale_spec_replaced_once(self):
        from nomorals.travel.watchers import ensure_schedule

        sched, _ = _sched()
        self.assertTrue(ensure_schedule(sched))
        first = _by_name(sched, "price watch")[0]
        # A genuinely different cadence is still a replacement,
        # exactly once — the canonical comparison must not freeze
        # a stale job in place.
        self.assertTrue(ensure_schedule(sched, spec="0 8 * * *"))
        rows = _by_name(sched, "price watch")
        self.assertEqual(len(rows), 1)
        self.assertNotEqual(rows[0]["id"], first["id"])
        self.assertTrue(ensure_schedule(sched, spec="0 8 * * *"))
        self.assertEqual(_by_name(sched, "price watch")[0]["id"],
                         rows[0]["id"])

    def test_guardrails_registers_canonical_marketing_job(self):
        from nomorals.marketing import guardrails

        sched, db = _sched()
        self.assertTrue(guardrails.ensure_schedule(sched))
        rows = _by_name(sched, "marketing guardrails daily")
        self.assertEqual(len(rows), 1)
        payload = db.query(
            "SELECT payload FROM schedule_jobs WHERE id=?",
            (rows[0]["id"],))[0]["payload"]
        self.assertIn("__marketing_guardrails_tick__", payload)
        self.assertTrue(guardrails.ensure_schedule(sched))
        self.assertEqual(_by_name(sched, "marketing guardrails daily")
                         [0]["id"], rows[0]["id"])

    def test_marketing_jobs_no_churn_all_three(self):
        from nomorals.marketing.jobs import ensure_marketing_jobs

        sched, _ = _sched()
        first = ensure_marketing_jobs(sched)
        self.assertTrue(all(r["ok"] for r in first))
        first_ids = {j["name"]: j["id"]
                     for j in sched.list_jobs()
                     if j["name"].startswith("marketing ")}
        self.assertEqual(len(first_ids), 3)
        second = ensure_marketing_jobs(sched)
        self.assertTrue(all(r["already_scheduled"] for r in second))
        second_ids = {j["name"]: j["id"]
                      for j in sched.list_jobs()
                      if j["name"].startswith("marketing ")}
        self.assertEqual(second_ids, first_ids)


class CensusAdjudicationTests(unittest.TestCase):
    def test_league_and_jam_reach_the_brain(self):
        # The slice-43 re-pin evidence, without the 5-minute full
        # registry build: the walker itself flags both branches as
        # model-backed through the engine construction — the same
        # chain slice 12 measured for quiz/reclaim.
        from nomorals.agents.partner.runtime_games import (
            RuntimeGamesMixin,
        )

        for name in ("_control_jam", "_control_league"):
            backed, evidence = _fn_model_backed(
                getattr(RuntimeGamesMixin, name))
            self.assertTrue(backed, f"{name}: {evidence}")
            self.assertIn("brain_for", evidence)


class PruneRetentionTests(unittest.TestCase):
    def test_prune_without_retention_removes_nothing(self):
        import tempfile

        home = tempfile.mkdtemp(prefix="nm-s43-prune-")
        store = SnapshotStore(home)
        old_dir = store.snapshot_dir("old1")
        old_dir.mkdir(parents=True, exist_ok=True)
        (old_dir / "dom.html").write_text("<html>old</html>")
        store.add(Snapshot(
            id="old1", url="https://example.com/old",
            captured_at=time.time() - 200 * 86400, captured_iso="",
            title="old", kind="capture", source="devon-browser",
            rendered=False, render_reason="", content_hash="x",
            render_hash="y", dom_path=str(old_dir / "dom.html"),
            screenshot_path=""))
        # No retention set: 0 = keep forever, so the 200-day-old
        # snapshot survives the tick. Pruning is opt-in.
        self.assertEqual(store.retention_days, 0)
        out = prune(SnapshotStore(home))
        self.assertEqual(out["removed_count"], 0)
        self.assertIsNotNone(SnapshotStore(home).get("old1"))
        # ...and an explicit retention prunes the same store.
        set_retention(store, 30)
        out = prune(SnapshotStore(home))
        self.assertEqual(out["removed_count"], 1)
        self.assertIsNone(SnapshotStore(home).get("old1"))


class GroupedListingPublicTests(unittest.TestCase):
    def test_none_capability_is_available_not_rejected(self):
        reg = ToolRegistry()
        reg.register("public_tool", lambda: {"ok": True},
                     description="public",
                     capability="none", annotations={"read_only": True})
        reg.register("gated_tool", lambda: {"ok": True},
                     description="gated",
                     capability="admin.danger")
        listing = reg.grouped_listing(
            capabilities=CapabilitySet.none())
        sections = {}
        current = None
        for line in listing.splitlines():
            if line.startswith("## "):
                current = line[3:].rsplit(" (", 1)[0]
                sections[current] = []
            elif line.startswith("- ") and current:
                sections[current].append(line)
        self.assertIn("- public_tool(",
                      "\n".join(sections["available now"]))
        self.assertIn("- gated_tool(",
                      "\n".join(sections["rejected unless authority"]))
        # schemas() agrees: the public tool is listed for a caller
        # with no grants, the gated one is hidden.
        names = [s["name"] for s in reg.schemas(
            capabilities=CapabilitySet.none())]
        self.assertIn("public_tool", names)
        self.assertNotIn("gated_tool", names)


class StreamHealthTests(unittest.TestCase):
    def test_health_via_shared_http_seam_on_loopback(self):
        from nomorals.tools.stream import _health

        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps({"ok": True, "uptime": 1}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        thread = threading.Thread(target=server.serve_forever,
                                  daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            self.assertEqual(
                _health(f"http://127.0.0.1:{port}"),
                {"ok": True, "uptime": 1})
        finally:
            server.shutdown()
            server.server_close()
        # Unreachable stays a None answer, never a raise.
        self.assertIsNone(_health("http://127.0.0.1:1"))


class TelegramOriginTests(unittest.TestCase):
    def test_fresh_origin_empty_on_bare_adapter(self):
        from nomorals.social.chat.base import ChatKind, ChatRef
        from nomorals.social.chat.telegram import (
            TelegramAdapter,
            TelegramBotAdapter,
        )

        ref = ChatRef(platform="telegram", chat_id="777",
                      kind=ChatKind.DM)
        for cls in (TelegramAdapter, TelegramBotAdapter):
            adapter = object.__new__(cls)
            # No __init__ ran: no inbound history at all.
            self.assertEqual(adapter._fresh_origin(ref), "")


class OrphanGuardrailsTickTests(unittest.TestCase):
    def test_guardrails_tick_orphan_is_gone(self):
        # Slice 43: scheduling.py's __guardrails_tick__ ran
        # run_guardrails_once, which no job ever fired — the
        # guardrails job fires __marketing_guardrails_tick__
        # (marketing/tools.py). The orphan is removed, so the
        # builtins registry holds the marketing tick only.
        from nomorals.tools.registry import ToolRegistry

        reg = ToolRegistry().register_builtins()
        self.assertNotIn("__guardrails_tick__", reg._tools)
        self.assertIn("__marketing_guardrails_tick__", reg._tools)


if __name__ == "__main__":
    unittest.main()
