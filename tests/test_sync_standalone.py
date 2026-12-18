"""Sync + relay standalone surfaces: chat, brain tool, scheduler
job, AutoSync lifecycle, producers, configurable caps, honest
push/pull direction, namespace merge with no key drop, and the
relay failure-state regression (a sync/comment failure must never
orphan a filed ticket)."""
from __future__ import annotations

import io
import json
import os
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.storage.db import Database
from nomorals.sync import LocalPeer, SyncEngine, SyncStore
from nomorals.sync import cli as sync_cli
from nomorals.sync import jobs as sync_jobs
from nomorals.sync import producers, surface
from nomorals.sync.config import SyncConfig
from nomorals.sync.http_peer import HttpSyncPeer
from nomorals.sync.ns_store import load_set, save_namespace


def _ctx(db=None, device="dev-a", peer_store=None, prefs=None):
    ctx = SimpleNamespace(
        db=db or Database(":memory:"),
        settings=SimpleNamespace(
            hub=SimpleNamespace(url="", token="", request_timeout=5.0),
            home_path=None),
        device_id=device, extras={})
    if peer_store is not None:
        ctx._sync_peer_store = peer_store
    if prefs is not None:
        ctx._preferences_store = prefs
    return ctx


def _store(device):
    return SyncStore(Database(":memory:"), device_id=device)


class FakePrefs:
    """PreferenceStore shape: domains/get_weights/get/update_weight."""

    def __init__(self, weights=None):
        self.weights = weights or {}  # (domain, axis, value) -> float

    def domains(self):
        return ["music", "books"]

    def get_weights(self, domain):
        out = {}
        for (d, axis, value), w in self.weights.items():
            if d == domain:
                out.setdefault(axis, {})[value] = w
        return out

    def get_weight(self, domain, axis, value):
        return self.weights.get((domain, axis, value), 0.0)

    def update_weight(self, domain, axis, value, delta):
        if domain not in self.domains():
            return 0.0
        key = (domain, axis, value)
        self.weights[key] = self.weights.get(key, 0.0) + delta
        return self.weights[key]


class RoundTripTests(unittest.TestCase):
    def test_two_stores_round_trip_and_conflict_lww(self):
        a, b = _store("a"), _store("b")
        a.put("theme", {"mode": "dark"})
        ea = SyncEngine(a.db, a)
        out = ea.sync(LocalPeer(b), peer_id="b")
        self.assertEqual(out.pushed, 1)
        self.assertEqual(b.get("theme").value, {"mode": "dark"})
        # Concurrent same-field edits: later HLC wins both ways.
        a.put("theme", {"mode": "light"})
        time.sleep(0.01)
        b.put("theme", {"mode": "solarized"})
        ea.sync(LocalPeer(b), peer_id="b")
        SyncEngine(b.db, b).sync(LocalPeer(a), peer_id="a")
        self.assertEqual(a.get("theme").value, {"mode": "solarized"})
        self.assertEqual(b.get("theme").value, {"mode": "solarized"})

    def test_namespace_merge_no_key_drop_plain_push_pull(self):
        a, b = _store("a"), _store("b")
        for store, dev, key, val in [(a, "a", "x", 1), (b, "b", "y", 2)]:
            ns = load_set(store, dev).get_or_create("prefs", "map")
            ns.put(key, val)
            save_namespace(store, ns)
        SyncEngine(a.db, a).sync(LocalPeer(b), peer_id="b")
        self.assertEqual(load_set(a, "a").get("prefs").value(),
                         {"x": 1, "y": 2})
        self.assertEqual(load_set(b, "b").get("prefs").value(),
                         {"x": 1, "y": 2})
        # Converged: a second sync moves nothing (no ping-pong).
        again = SyncEngine(a.db, a).sync(LocalPeer(b), peer_id="b")
        self.assertEqual((again.pushed, again.pulled), (0, 0))

    def test_counter_and_list_namespaces_merge(self):
        a, b = _store("a"), _store("b")
        for store, dev in [(a, "a"), (b, "b")]:
            nset = load_set(store, dev)
            counter = nset.get_or_create("hits", "counter")
            counter.increment(3 if dev == "a" else 4)
            save_namespace(store, counter)
            lst = nset.get_or_create("notes", "list")
            lst.append(dev)
            save_namespace(store, lst)
        SyncEngine(a.db, a).sync(LocalPeer(b), peer_id="b")
        self.assertEqual(load_set(a, "a").get("hits").value(), 7)
        self.assertEqual(sorted(load_set(b, "b").get("notes").value()),
                         ["a", "b"])


class DirectionTests(unittest.TestCase):
    def test_push_only_pushes_pull_only_pulls(self):
        peer = _store("peer")
        peer.put("from-peer", {"v": 1})
        ctx = _ctx(peer_store=peer)
        session = surface.build_session(ctx)
        session.store.put("from-me", {"v": 2})
        out = surface.run_sync(session, "push")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["result"]["direction"], "push")
        self.assertEqual(out["result"]["pulled"], 0)
        self.assertIsNotNone(peer.get("from-me"))
        self.assertIsNone(session.store.get("from-peer"))
        out = surface.run_sync(session, "pull")
        self.assertEqual(out["result"]["pushed"], 0)
        self.assertIsNotNone(session.store.get("from-peer"))

    def test_no_peer_is_honest(self):
        out = surface.run_sync(surface.build_session(_ctx()), "push")
        self.assertFalse(out["ok"])
        self.assertIn("NM_HUB_URL", out["error"])


class ChatHandlerTests(unittest.TestCase):
    def test_verbs_render_designed_with_buttons_and_home(self):
        peer = _store("peer")
        ctx = _ctx(peer_store=peer)
        for tail in ["", "status", "help", "keys",
                     'put theme {"mode":"dark"}', "get theme",
                     "push", "pull", "preview", "history", "gc",
                     "digest", "peer", "publish", "apply", "auto",
                     "ns list", "ns create prefs map",
                     'ns put prefs lang "en"', "ns get prefs",
                     "ns conflicts", "ns merge", "ns delete prefs",
                     "delete theme", "bogus"]:
            msg = surface.control_sync(tail, context=ctx)
            self.assertIn("╭─", msg.text, tail)
            self.assertTrue(msg.buttons, tail)
            flat = [cmd for row in msg.buttons for _, cmd in row]
            self.assertIn("menu", flat, tail)  # Home
            self.assertIn("`", msg.text, tail)  # copyable commands

    def test_chat_push_direction_and_ns_delete(self):
        peer = _store("peer")
        peer.put("theirs", {"v": 1})
        ctx = _ctx(peer_store=peer)
        surface.control_sync('put mine {"v":2}', context=ctx)
        msg = surface.control_sync("push", context=ctx)
        self.assertIn("↑", msg.text)
        self.assertIsNotNone(peer.get("mine"))
        session = surface.build_session(ctx)
        self.assertIsNone(session.store.get("theirs"))


class BrainToolTests(unittest.TestCase):
    def test_tool_dispatch_and_tick(self):
        from nomorals.tools import registry as tool_registry
        from nomorals.tools import sync as sync_tool

        peer = _store("peer")
        ctx = _ctx(peer_store=peer)
        reg = tool_registry.ToolRegistry(ctx)
        sync_tool.register(reg)
        self.assertIsNotNone(reg.get("sync"))
        self.assertIsNotNone(reg.get("__sync_tick__"))
        fn = reg._tools["sync"].fn
        self.assertTrue(fn(action="put", key="k",
                           value={"v": 1})["ok"])
        self.assertEqual(fn(action="get", key="k")["value"], {"v": 1})
        self.assertTrue(fn(action="push")["ok"])
        self.assertIsNotNone(peer.get("k"))
        self.assertTrue(fn(action="ns", sub="create", name="n")["ok"])
        self.assertTrue(fn(action="ns", sub="put", name="n", key="a",
                           value=1)["ok"])
        self.assertEqual(fn(action="ns", sub="get", name="n")["value"],
                         {"a": 1})
        self.assertFalse(fn(action="nope")["ok"])
        tick = reg._tools["__sync_tick__"].fn()
        self.assertTrue(tick["ok"], tick)


class JobAndAutoSyncTests(unittest.TestCase):
    class FakeScheduler:
        def __init__(self):
            self.jobs = []
            self.removed = []

        def list_jobs(self):
            return list(self.jobs)

        def add(self, name, spec, kind, payload, overlap_policy=None):
            job = {"id": len(self.jobs) + 1, "name": name, "spec": spec,
                   "kind": kind, "payload": payload,
                   "overlap_policy": overlap_policy}
            self.jobs.append(job)
            return job

        def remove(self, job_id):
            self.removed.append(job_id)
            self.jobs = [j for j in self.jobs if j["id"] != job_id]

        def set_overlap_policy(self, job_id, policy):
            for job in self.jobs:
                if job["id"] == job_id:
                    job["overlap_policy"] = policy

    def test_ensure_job_interval_idempotent_and_off_removes(self):
        sched = self.FakeScheduler()
        job = sync_jobs.ensure_sync_job(sched)
        self.assertEqual(job["name"], "device sync")
        self.assertEqual(job["payload"]["tool"], "__sync_tick__")
        self.assertEqual(job["spec"], "every 15m")
        again = sync_jobs.ensure_sync_job(sched)
        self.assertEqual(again["id"], job["id"])
        self.assertEqual(len(sched.jobs), 1)
        # Cadence change replaces.
        sync_jobs.ensure_sync_job(sched, spec="every 5m")
        self.assertEqual(sched.jobs[0]["spec"], "every 5m")
        # Off mode removes the stale job.
        cfg = SyncConfig.from_env({"NM_SYNC_MODE": "off"})
        self.assertIsNone(sync_jobs.ensure_sync_job(sched, cfg=cfg))
        self.assertEqual(sched.jobs, [])

    def test_autosync_start_stop_stats(self):
        peer = _store("peer")
        ctx = _ctx(peer_store=peer)
        cfg = SyncConfig.from_env(
            {"NM_SYNC_AUTOSYNC_INTERVAL_S": "60",
             "NM_SYNC_AUTOSYNC_DEBOUNCE_S": "0"})
        out = sync_jobs.start_autosync(ctx, cfg)
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["stats"]["running"])
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if sync_jobs.autosync_stats(ctx)["stats"]["runs"] >= 1:
                break
            time.sleep(0.05)
        stats = sync_jobs.autosync_stats(ctx)["stats"]
        self.assertGreaterEqual(stats["runs"], 1)
        stopped = sync_jobs.stop_autosync(ctx)
        self.assertFalse(stopped["stats"]["running"])
        self.assertFalse(sync_jobs.autosync_stats(ctx)["running"])

    def test_autosync_without_peer_is_honest(self):
        out = sync_jobs.start_autosync(_ctx())
        self.assertFalse(out["ok"])
        self.assertIn("NM_HUB_URL", out["error"])


class CapsTests(unittest.TestCase):
    def test_env_caps_and_unlimited(self):
        cfg = SyncConfig.from_env({
            "NM_SYNC_PUSH_MAX_BYTES": "0",
            "NM_SYNC_PULL_LIMIT": "0",
            "NM_SYNC_PREVIEW_KEY_CAP": "0",
            "NM_SYNC_CHUNK_SIZE": "0",
            "NM_SYNC_TOMBSTONE_GRACE_DAYS": "0",
            "NM_SYNC_MODE": "live",
            "NM_SYNC_JOB_SPEC": "every 2m",
        })
        self.assertEqual(cfg.push_max_bytes, 0)
        self.assertEqual(cfg.pull_limit, 0)
        self.assertEqual(cfg.preview_key_cap, 0)
        self.assertEqual(cfg.chunk_size, 0)
        self.assertEqual(cfg.tombstone_grace_s, 0)
        self.assertEqual(cfg.mode, "live")
        self.assertEqual(cfg.job_spec, "every 2m")
        self.assertEqual(SyncConfig.from_env({}).mode, "interval")

    def test_http_peer_push_max_bytes_param(self):
        peer = HttpSyncPeer("http://hub.invalid", push_max_bytes=0,
                            pull_limit=0)
        self.assertEqual(peer.push_max_bytes, 0)
        self.assertEqual(peer.pull_limit, 0)
        self.assertEqual(peer.describe()["push_max_bytes"], 0)
        batches = []
        peer._push_batch = lambda docs: batches.append(docs) or len(docs)
        store = _store("a")
        recs = [store.put(f"k{i}", {"blob": "x" * 1000})
                for i in range(5)]
        self.assertEqual(peer.push_records(recs), 5)
        self.assertEqual(len(batches), 1)  # unlimited: no split
        small = HttpSyncPeer("http://hub.invalid", push_max_bytes=1500)
        batches.clear()
        small._push_batch = lambda docs: batches.append(docs) or len(docs)
        small.push_records(recs)
        self.assertGreater(len(batches), 1)

    def test_preview_cap_zero_shows_all_and_history_unlimited(self):
        peer = _store("peer")
        ctx = _ctx(peer_store=peer)
        session = surface.build_session(
            ctx, SyncConfig.from_env({"NM_SYNC_PREVIEW_KEY_CAP": "0",
                                      "NM_SYNC_CHUNK_SIZE": "0"}))
        for i in range(60):
            session.store.put(f"k{i}", {"v": i})
        out = surface.preview_op(session, "push")
        self.assertEqual(len(out["preview"]["push_keys"]), 60)
        surface.run_sync(session, "push")
        hist = surface.history_op(session, limit=0)
        self.assertGreaterEqual(hist["count"], 1)


class ProducerTests(unittest.TestCase):
    def test_preferences_publish_sync_apply_round_trip(self):
        prefs_a = FakePrefs({("music", "genre", "afrobeats"): 2.5,
                             ("books", "genre", "fantasy"): 1.0})
        peer = _store("peer")
        ctx_a = _ctx(peer_store=peer, prefs=prefs_a)
        out = surface.run_sync(surface.build_session(ctx_a), "push")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["publish"]["changed"], 2)
        # Second device pulls and applies into its own organ.
        prefs_b = FakePrefs()
        ctx_b = _ctx(device="dev-b", peer_store=peer, prefs=prefs_b)
        # Point B's peer at the shared store: pull from it.
        out_b = surface.run_sync(surface.build_session(ctx_b), "pull")
        self.assertTrue(out_b["ok"], out_b)
        self.assertEqual(prefs_b.get_weight("music", "genre",
                                            "afrobeats"), 2.5)
        self.assertEqual(out_b["apply"]["applied"], 2)
        # Change-only publish: nothing new, nothing re-stamped.
        again = producers.publish_from_context(
            ctx_a, surface.build_session(ctx_a).store, "dev-a")
        self.assertEqual(again["changed"], 0)

    def test_predefined_namespace_registered(self):
        specs = producers.predefined_namespaces()
        self.assertIn({"name": "devon:preferences", "kind": "map",
                       "producer": "preferences"}, specs)


class SyncCliTests(unittest.TestCase):
    def test_cli_main_verbs_and_direction(self):
        with tempfile.TemporaryDirectory() as tmp:
            peer_db = str(Path(tmp) / "peer.db")
            peer = SyncStore(Database(peer_db), device_id="peer")
            peer.put("theirs", {"v": 1})
            ctx = _ctx()
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(sync_cli.main(
                    ["put", "mine", '{"v": 2}'], lambda: ctx), 0)
                self.assertEqual(sync_cli.main(
                    ["push", "--peer-db", peer_db], lambda: ctx), 0)
            session = surface.build_session(ctx)
            self.assertIsNone(session.store.get("theirs"))  # push only
            with redirect_stdout(io.StringIO()):
                self.assertEqual(sync_cli.main(
                    ["pull", "--peer-db", peer_db], lambda: ctx), 0)
                self.assertEqual(sync_cli.main(
                    ["ns", "create", "n", "--type", "counter"],
                    lambda: ctx), 0)
                self.assertEqual(sync_cli.main(
                    ["ns", "incr", "n", "3"], lambda: ctx), 0)
                self.assertEqual(sync_cli.main(
                    ["ns", "delete", "n"], lambda: ctx), 0)
                self.assertEqual(sync_cli.main(
                    ["status", "--json"], lambda: ctx), 0)
            self.assertIsNotNone(session.store.get("theirs"))
            with redirect_stderr(io.StringIO()):
                self.assertEqual(sync_cli.main(["bogus"], lambda: ctx), 2)
                self.assertEqual(sync_cli.main(["push"], lambda: ctx), 3)


# ── relay ────────────────────────────────────────────────────────────

class FakeGitHub:
    def __init__(self):
        self.issues = {}
        self.comments = {}
        self.next_number = 1
        self.fail_create = False
        self.fail_comment = False
        self.fail_get = False
        self.fail_close = False

    def create_issue(self, repo, title, body="", labels=None):
        if self.fail_create:
            raise RuntimeError("github said no")
        number = self.next_number
        self.next_number += 1
        issue = {"number": number, "state": "open", "comments": 0,
                 "url": f"https://example.test/{repo}/issues/{number}"}
        self.issues[(repo, number)] = issue
        self.comments[(repo, number)] = []
        return dict(issue)

    def comment_issue(self, repo, number, body):
        if self.fail_comment:
            raise RuntimeError("comment refused")
        cid = len(self.comments[(repo, number)]) + 1
        self.comments[(repo, number)].append(
            {"id": cid, "body": body, "user": {"login": "devon"}})
        return {"id": cid}

    def get_issue(self, repo, number):
        if self.fail_get:
            raise RuntimeError("github unreachable")
        return dict(self.issues[(repo, number)])

    def list_issue_comments(self, repo, number):
        if self.fail_get:
            raise RuntimeError("github unreachable")
        return list(self.comments[(repo, number)])

    def close_issue(self, repo, number):
        if self.fail_close:
            raise RuntimeError("close refused")
        self.issues[(repo, number)]["state"] = "closed"
        return dict(self.issues[(repo, number)])


class RelayCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="nm-relay-sync-")
        from nomorals.relay.store import TicketRelayStore

        self.store = TicketRelayStore(
            Path(self.tmp.name) / "relay" / "tickets.json")
        self.gh = FakeGitHub()
        self.sent = []

    def tearDown(self):
        self.tmp.cleanup()

    def _engine(self):
        from nomorals.relay.relay import RelayEngine

        return RelayEngine(
            self.gh, send=lambda chat, text: self.sent.append((chat, text)))

    def _open(self):
        out = self._engine().open_ticket(
            self.store, repo="acme/widgets", title="Crash",
            reporter="Ada", origin_chat="discord:1")
        assert out["ok"], out
        return out

    def _ctx(self):
        return SimpleNamespace(
            settings=SimpleNamespace(home_path=Path(self.tmp.name)),
            _ticket_relay_store=self.store,
            _ticket_github=self.gh,
            _ticket_send=lambda chat, text: self.sent.append((chat, text)),
            extras={})


class RelayFailureStateTests(RelayCase):
    def test_sync_failure_keeps_ticket_open_and_retryable(self):
        out = self._open()
        self.assertEqual(out["repo"], "acme/widgets")
        self.assertEqual(out["reporter"], "Ada")
        self.gh.fail_get = True
        failed = self._engine().sync_all(self.store)
        self.assertEqual(failed["synced"], 0)
        self.assertEqual(failed["failed"], 1)
        link = self.store.get(out["ref"])
        self.assertEqual(link.state, "open")  # NOT orphaned as failed
        self.assertEqual(link.failures[-1]["kind"], "sync")
        # And the next tick still touches it.
        self.gh.fail_get = False
        done = self._engine().sync_all(self.store)
        self.assertEqual(done["synced"], 1)

    def test_comment_and_close_failures_keep_state(self):
        out = self._open()
        self.gh.fail_comment = True
        comment = self._engine().post_comment(
            self.store, out["ref"], text="hi")
        self.assertFalse(comment["ok"])
        self.assertEqual(comment["repo"], "acme/widgets")
        self.assertEqual(self.store.get(out["ref"]).state, "open")
        self.gh.fail_close = True
        close = self._engine().close_ticket(self.store, out["ref"])
        self.assertFalse(close["ok"])
        self.assertEqual(close["repo"], "acme/widgets")
        self.assertEqual(self.store.get(out["ref"]).state, "open")

    def test_create_failure_still_failed(self):
        self.gh.fail_create = True
        out = self._engine().open_ticket(
            self.store, repo="acme/widgets", title="Crash")
        self.assertFalse(out["ok"])
        self.assertEqual(out["repo"], "acme/widgets")
        link = self.store.get(out["ref"])
        self.assertEqual(link.state, "failed")
        self.assertEqual(link.failures[-1]["kind"], "create")

    def test_record_failure_inference(self):
        out = self._open()
        self.store.record_failure(out["ref"], "boom")
        self.assertEqual(self.store.get(out["ref"]).state, "open")


class RelaySurfaceTests(RelayCase):
    def test_control_ticket_buttons_lookup_and_reporter(self):
        from nomorals.relay import surface as relay_surface

        ctx = self._ctx()
        msg = relay_surface.control_ticket(
            "open acme/widgets | Crash | it dies", context=ctx,
            chat="discord:1", reporter="Ada", reporter_id="111")
        self.assertIn("acme/widgets#1", msg.text)
        self.assertIn("Ada", msg.text)
        flat = [cmd for row in msg.buttons for _, cmd in row]
        self.assertIn("menu", flat)
        # Lookup by issue via find_by_issue.
        status = relay_surface.control_ticket(
            "status acme/widgets#1", context=ctx, chat="discord:1")
        self.assertIn("Crash", status.text)
        board = relay_surface.control_ticket(
            "list", context=ctx, chat="discord:1")
        self.assertIn("Ada", board.text)
        sync = relay_surface.control_ticket(
            "sync", context=ctx, chat="discord:1")
        self.assertIn("synced 1 ticket(s)", sync.text)
        comment = relay_surface.control_ticket(
            f"comment {self.store.list_all()[0].ref} | looking",
            context=ctx, chat="discord:1", reporter="Ada")
        self.assertIn("acme/widgets#1", comment.text)
        self.assertNotIn("None#", comment.text)

    def test_caps_env(self):
        from nomorals.relay.config import RelayConfig
        from nomorals.relay.jobs import ensure_ticket_relay_job

        with mock.patch.dict(os.environ,
                            {"NM_RELAY_COMMENT_PREVIEW": "0",
                             "NM_RELAY_JOB_SPEC": "every 5m"}):
            cfg = RelayConfig.from_env()
            self.assertEqual(cfg.comment_preview, 0)
            self.assertEqual(cfg.clip_preview("x" * 900), "x" * 900)

            class Sched:
                def __init__(self):
                    self.jobs = []

                def list_jobs(self):
                    return self.jobs

                def add(self, name, spec, kind, payload,
                        overlap_policy=None):
                    job = {"id": 1, "name": name, "spec": spec,
                           "overlap_policy": overlap_policy}
                    self.jobs.append(job)
                    return job

            job = ensure_ticket_relay_job(Sched())
            self.assertEqual(job["spec"], "every 5m")

    def test_cli_main(self):
        from nomorals.relay import cli as relay_cli

        ctx = self._ctx()
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(relay_cli.main(
                ["open", "acme/widgets", "|", "Crash", "|", "it dies"],
                lambda: ctx), 0)
            self.assertEqual(relay_cli.main(["list"], lambda: ctx), 0)
            self.assertEqual(relay_cli.main(
                ["status", "acme/widgets#1"], lambda: ctx), 0)
            self.assertEqual(relay_cli.main(["sync"], lambda: ctx), 0)
            self.assertEqual(relay_cli.main(
                ["sync", "--json"], lambda: ctx), 0)
        text = out.getvalue()
        self.assertIn("acme/widgets#1", text)
        self.assertIn('"synced": 1', text)
        ref = self.store.list_all()[0].ref
        with redirect_stdout(io.StringIO()):
            self.assertEqual(relay_cli.main(
                ["comment", ref, "|", "on it"], lambda: ctx), 0)
            self.assertEqual(relay_cli.main(
                ["close", ref], lambda: ctx), 0)
        self.assertEqual(self.store.get(ref).state, "closed")
        with redirect_stderr(io.StringIO()):
            self.assertEqual(relay_cli.main(["bogus"], lambda: ctx), 2)


if __name__ == "__main__":
    unittest.main()
