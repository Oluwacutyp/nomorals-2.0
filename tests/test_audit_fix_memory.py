"""Audit fixes — memory/cognition/retrieval: H-14 (embedding fallback),
H-34 (FTS write paths + scheduled repair), H-35 (backend options),
M-17 (spine alignment + SQLite cognition stores)."""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

from nomorals.cognition.calibration import CalibrationStore
from nomorals.cognition.thinking import ThinkingStore
from nomorals.cognition.trajectories import TrajectoryStore
from nomorals.memory import MemoryManager, MemoryRecord
from nomorals.memory.base import MemoryKind
from nomorals.memory.cadence import (
    MAINTENANCE_JOB_NAME,
    ensure_maintenance_job,
    maintenance_now,
    maintenance_status,
    maybe_run_maintenance,
)
from nomorals.memory.embeddings import Embedder
from nomorals.memory.embeddings import _stem as _memory_stem
from nomorals.memory.hybrid import rrf_fuse as memory_rrf
from nomorals.memory.vector_backends import LegacyStoreBackend
from nomorals.retrieval.spine import (
    HashEmbedder,
    cosine_sim,
    tokenize,
)
from nomorals.retrieval.spine import (
    _stem as _spine_stem,
)
from nomorals.retrieval.spine import (
    rrf_fuse as spine_rrf,
)
from nomorals.storage.db import Database


class _Context:
    def __init__(self, db: Database):
        self.db = db
        self.settings = None
        self.router = None


def _memory():
    db = Database(":memory:")
    db.migrate()
    mgr = MemoryManager(_Context(db), vector_backend="legacy")
    return db, mgr


# ── H-14: embedding fallback ─────────────────────────────────────────────

class _FakeEmbedRouter:
    """Router stand-in: embed_safe serves or fails on demand."""

    def __init__(self, dim: int = 256, *, fail: bool = False,
                 fail_texts: bool = False):
        self.dim = dim
        self.fail = fail
        self.fail_texts = fail_texts
        self.probe_calls = 0

    def providers(self):
        return ["fake"]

    def get(self, name):
        m = mock.Mock()
        m.capabilities = {"embed"}
        return m

    def embed_safe(self, texts, **kw):
        if texts == ["probe"]:
            self.probe_calls += 1
        if self.fail or (self.fail_texts and texts != ["probe"]):
            return [], "fake provider down"
        return ([[0.1] * self.dim for _ in texts], "")


class _Bus:
    def __init__(self):
        self.events: list[tuple[str, dict]] = []

    def emit(self, event, **fields):
        self.events.append((event, fields))


class H14EmbedderTests(unittest.TestCase):
    def test_provider_dimensions_never_move_store_dim(self):
        router = _FakeEmbedRouter(dim=256)
        emb = Embedder(provider="auto", dimensions=512, router=router)
        vec = emb.embed("hello world")
        self.assertEqual(len(vec), 512)
        self.assertEqual(emb.dimensions, 512)
        # Provider vector [0.1]*256, padded to 512 and L2-normalized:
        # first 256 entries are 0.0625, the rest 0.
        self.assertAlmostEqual(vec[0], 0.0625, places=6)
        self.assertEqual(vec[511], 0.0)

    def test_hashing_fallback_sets_health_flag_and_bus_event(self):
        bus = _Bus()
        emb = Embedder(provider="auto", dimensions=128,
                       router=_FakeEmbedRouter(fail=True), bus=bus)
        vec = emb.embed("hello")
        self.assertEqual(len(vec), 128)
        self.assertTrue(emb.degraded)
        self.assertEqual(emb.health()["consecutive_fallbacks"], 1)
        self.assertIn("embedding.fallback",
                      [e for e, _ in bus.events])
        self.assertIn("degraded", emb.stats_snapshot())
        self.assertTrue(emb.stats_snapshot()["degraded"])

    def test_raise_mode_propagates_provider_error(self):
        emb = Embedder(provider="auto", dimensions=64,
                       router=_FakeEmbedRouter(fail=True),
                       fallback_mode="raise")
        with self.assertRaises(RuntimeError):
            emb.embed("hello")
        # Still raising on the next call while the provider is down.
        with self.assertRaises(RuntimeError):
            emb.embed("hello")

    def test_reprobe_on_ttl(self):
        import time as _time

        router = _FakeEmbedRouter(fail=True)
        emb = Embedder(provider="auto", dimensions=64, router=router)
        self.assertEqual(len(emb.embed("x")), 64)
        self.assertEqual(router.probe_calls, 1)
        # TTL not expired: the cached failure stands, no re-probe.
        self.assertEqual(len(emb.embed("x")), 64)
        self.assertEqual(router.probe_calls, 1)
        # Simulate TTL expiry by moving the probe timestamp back.
        emb._auto_probed_at = _time.time() - emb.probe_ttl_s - 1
        router.fail = False
        vec = emb.embed("y")
        self.assertEqual(router.probe_calls, 2)
        # Provider vector [0.1]*256 truncated to the pinned 64 dims,
        # then L2-normalized: 0.1 / (0.1 * sqrt(64)) = 0.125.
        self.assertEqual(len(vec), 64)
        self.assertAlmostEqual(vec[0], 0.125, places=6)
        self.assertFalse(emb.degraded)

    def test_reprobe_after_consecutive_fallback_threshold(self):
        router = _FakeEmbedRouter(fail_texts=True)
        emb = Embedder(provider="auto", dimensions=64, router=router,
                       reprobe_after_fallbacks=1)
        self.assertEqual(len(emb.embed("x")), 64)  # probe ok, embed fails
        self.assertEqual(router.probe_calls, 1)
        # One consecutive fallback hits the threshold: next call re-probes.
        self.assertEqual(len(emb.embed("y")), 64)
        self.assertEqual(router.probe_calls, 2)


# ── Embedder spaces: hashing and provider vectors are not comparable ─────

class EmbedderSpaceTests(unittest.TestCase):
    def test_cache_never_serves_other_space_after_recovery(self):
        import time as _time

        bus = _Bus()
        router = _FakeEmbedRouter(fail=True)
        emb = Embedder(provider="auto", dimensions=64, router=router,
                       bus=bus)
        hashing_vec = emb.embed("same text")
        self.assertTrue(emb.last_space.startswith("hashing:"), emb.last_space)
        self.assertNotAlmostEqual(hashing_vec[0], 0.125, places=6)
        # Provider recovers; probe TTL expires. The same text must NOT
        # be served its cached hashing vector (the old cache key
        # ignored which lane produced the vector).
        router.fail = False
        emb._auto_probed_at = _time.time() - emb.probe_ttl_s - 1
        semantic_vec = emb.embed("same text")
        self.assertAlmostEqual(semantic_vec[0], 0.125, places=6)
        self.assertTrue(emb.last_space.startswith("router:"), emb.last_space)
        health = emb.health()
        self.assertTrue(health["mixed_spaces"])
        self.assertEqual(len(health["spaces_seen"]), 2)
        self.assertEqual(health["last_space"], emb.last_space)
        changed = [f for e, f in bus.events
                   if e == "embedding.space_changed"]
        self.assertEqual(len(changed), 1)
        self.assertTrue(changed[0]["from_space"].startswith("hashing:"))
        self.assertTrue(changed[0]["to_space"].startswith("router:"))

    def test_batch_never_mixes_spaces(self):
        router = _FakeEmbedRouter()
        emb = Embedder(provider="auto", dimensions=64, router=router)
        semantic = emb.embed("alpha")
        self.assertAlmostEqual(semantic[0], 0.125, places=6)
        # Provider dies: "alpha" is cached semantic, "beta" is new.
        # The batch must come back in ONE space (hashing), not mixed.
        router.fail = True
        vecs = emb.embed_many(["alpha", "beta"])
        self.assertTrue(emb.last_space.startswith("hashing:"))
        reference = Embedder(provider="hashing", dimensions=64)
        self.assertEqual(vecs[0], reference.embed("alpha"))
        self.assertEqual(vecs[1], reference.embed("beta"))

    def test_legacy_backend_filters_by_space(self):
        db = Database(":memory:")
        db.migrate()
        try:
            backend = LegacyStoreBackend(db)
            vec = [1.0] + [0.0] * 7
            backend.put(vec, "hash-owner", space="hashing:ngram2:8")
            backend.put(vec, "router-owner",
                        space="router:auto:default:256->8")
            backend.put(vec, "legacy-owner")  # untagged, pre-tagging row
            hashing_hits = backend.search(
                vec, limit=10, space="hashing:ngram2:8")
            self.assertEqual({h.owner_id for h in hashing_hits},
                             {"hash-owner", "legacy-owner"})
            self.assertEqual(
                {h.owner_id: h.model for h in hashing_hits}["hash-owner"],
                "hashing:ngram2:8")
            router_hits = backend.search(
                vec, limit=10, space="router:auto:default:256->8")
            self.assertEqual({h.owner_id for h in router_hits},
                             {"router-owner", "legacy-owner"})
            # No space: historical unfiltered behaviour.
            self.assertEqual(len(backend.search(vec, limit=10)), 3)
            spaces = backend.stats_snapshot()["spaces"]
            self.assertEqual(spaces["hashing:ngram2:8"], 1)
            self.assertEqual(spaces["router:auto:default:256->8"], 1)
        finally:
            db.close()

    def test_manager_tags_vectors_and_search_respects_space(self):
        import time as _time

        db = Database(":memory:")
        db.migrate()
        try:
            router = _FakeEmbedRouter(fail=True)
            emb = Embedder(provider="auto", dimensions=64, router=router)
            mgr = MemoryManager(_Context(db), vector_backend="legacy",
                                embedder=emb)
            outage_id = mgr.remember("outage memory about zebras",
                                     kind=MemoryKind.FACT)
            model = db.query_one(
                "SELECT model FROM embeddings WHERE owner_id = ?",
                (outage_id,))["model"]
            self.assertTrue(model.startswith("hashing:"), model)
            # Provider recovers; new memories land in the router space.
            router.fail = False
            emb._auto_probed_at = _time.time() - emb.probe_ttl_s - 1
            recovered_id = mgr.remember("recovered memory about quasars",
                                        kind=MemoryKind.FACT)
            model = db.query_one(
                "SELECT model FROM embeddings WHERE owner_id = ?",
                (recovered_id,))["model"]
            self.assertTrue(model.startswith("router:"), model)
            # Semantic search in the router space must not compare
            # against the hashing-space vector.
            query_vec = emb.embed("quasars")
            hits = mgr.semantic.search(query_vec, limit=10,
                                       space=emb.last_space)
            owners = {h.owner_id for h in hits}
            self.assertIn(recovered_id, owners)
            self.assertNotIn(outage_id, owners)
            # The outage memory is not orphaned: lexical recall finds it.
            result = mgr.recall("zebras")
            self.assertIn(outage_id, [r.id for r in result.records])
        finally:
            db.close()


# ── H-34: FTS write paths + repair ────────────────────────────────────────

class H34MemoryTests(unittest.TestCase):
    def setUp(self):
        self.db, self.mgr = _memory()

    def tearDown(self):
        self.db.close()

    def _fts_rowids(self, text):
        return [h.rowid for h in self.mgr.fts.search(text)]

    def test_every_write_path_writes_fts(self):
        rid = self.mgr.remember("alpha bravo uniqueword", kind=MemoryKind.FACT)
        rowid = self.mgr._rowid(rid)
        self.assertEqual(self._fts_rowids("uniqueword"), [rowid])
        # remember_many
        ids = self.mgr.remember_many(
            [("charlie delta secondword", MemoryKind.FACT),
             ("echo foxtrot thirdword", MemoryKind.FACT)])
        self.assertEqual(self._fts_rowids("secondword"),
                         [self.mgr._rowid(ids[0])])
        self.assertEqual(self._fts_rowids("thirdword"),
                         [self.mgr._rowid(ids[1])])
        # update (content change re-indexes)
        self.mgr.update(rid, content="alpha bravo replacementword")
        self.assertEqual(self._fts_rowids("replacementword"), [rowid])
        self.assertEqual(self._fts_rowids("uniqueword"), [])
        # forget removes the FTS row
        self.mgr.forget(rid)
        self.assertEqual(self._fts_rowids("replacementword"), [])
        # forget_below removes low-importance records from FTS too
        low = self.mgr.remember("golf hotel lowword", kind=MemoryKind.EPISODE,
                                importance=0.05)
        low_rowid = self.mgr._rowid(low)
        self.assertEqual(self._fts_rowids("lowword"), [low_rowid])
        self.assertGreater(self.mgr.forget_below(0.5), 0)
        self.assertEqual(self._fts_rowids("lowword"), [])

    def test_repair_fts_rebuilds_missing_and_orphans(self):
        rid = self.mgr.remember("alpha bravo repairword", kind=MemoryKind.FACT)
        rowid = self.mgr._rowid(rid)
        self.db.execute('DELETE FROM "memories_fts"')
        self.assertEqual(self._fts_rowids("repairword"), [])
        # An orphaned FTS document (no live record behind it).
        self.db.execute(
            'INSERT INTO "memories_fts" (rowid, content) '
            'VALUES (999999, "orphanword")')
        report = self.mgr.repair_fts(dry_run=True)
        self.assertEqual(report["records_missing_fts"], 1)
        self.assertEqual(report["orphan_fts_documents"], 1)
        report = self.mgr.repair_fts()
        self.assertEqual(report["rebuilt"], 1)
        self.assertEqual(self._fts_rowids("repairword"), [rowid])
        self.assertEqual(self._fts_rowids("orphanword"), [])
        self.assertEqual(self.mgr.health()["parity"]["records_missing_fts"], [])

    def test_auto_repair_and_maintenance_cadence(self):
        self.mgr.remember("alpha bravo maintword", kind=MemoryKind.FACT)
        self.db.execute('DELETE FROM "memories_fts"')
        report = self.mgr.auto_repair()
        self.assertTrue(report["ok"])
        self.assertEqual(report["fts"]["rebuilt"], 1)
        self.assertEqual(self._fts_rowids("maintword"),
                         [self.mgr._rowid(
                             self.db.query("SELECT id FROM memories")[0]["id"])])
        # Cadence: first maybe_run runs, second is not due.
        first = maybe_run_maintenance(self.mgr)
        self.assertTrue(first["ran"])
        second = maybe_run_maintenance(self.mgr)
        self.assertFalse(second["ran"])
        status = maintenance_status(self.mgr)
        self.assertEqual(status["job"], MAINTENANCE_JOB_NAME)
        self.assertEqual(status["runs"], 1)
        self.assertTrue(status["last_report"])
        # Direct tick records the run too.
        now = maintenance_now(self.mgr)
        self.assertTrue(now["ok"])
        self.assertEqual(maintenance_status(self.mgr)["runs"], 2)
        self.assertIn("maintenance_cadence", self.mgr.health())


class _FakeScheduler:
    def __init__(self):
        self.jobs: list[dict] = []

    def list_jobs(self):
        return list(self.jobs)

    def add(self, name, spec, kind, payload):
        job = {"id": f"job-{len(self.jobs)}", "name": name, "spec": spec,
               "kind": kind, "payload": payload}
        self.jobs.append(job)
        return job

    def remove(self, job_id):
        self.jobs = [j for j in self.jobs if j["id"] != job_id]


class MaintenanceJobTests(unittest.TestCase):
    def test_ensure_maintenance_job_idempotent(self):
        db, mgr = _memory()
        try:
            sched = _FakeScheduler()
            ctx = _Context(db)
            ctx.memory = mgr
            out = ensure_maintenance_job(
                ctx, scheduler_factory=lambda c: sched)
            self.assertTrue(out["scheduled"])
            self.assertEqual(out["name"], MAINTENANCE_JOB_NAME)
            self.assertEqual(out["spec"], "every 86400s")
            self.assertEqual(
                sched.jobs[0]["payload"],
                {"tool": "memory", "args": {"action": "maintain"}})
            again = ensure_maintenance_job(
                ctx, scheduler_factory=lambda c: sched)
            self.assertTrue(again["already_scheduled"])
            self.assertEqual(len(sched.jobs), 1)
        finally:
            db.close()


# ── M-17: spine alignment ────────────────────────────────────────────────

class M17SpineTests(unittest.TestCase):
    def test_rrf_parity_spine_vs_memory(self):
        vec = ["a", "b", "c", "d"]
        bm25 = ["b", "a", "e"]
        via_spine = memory_rrf(vec, bm25, via_spine=True)
        local = memory_rrf(vec, bm25, via_spine=False)
        self.assertEqual(via_spine, local)
        # And the spine itself agrees with memory's (compensated) scores.
        fused = spine_rrf([vec, bm25], k=59)
        self.assertAlmostEqual(fused["a"], via_spine[0][1], places=9)

    def test_hash_embedder_default_dim_512(self):
        self.assertEqual(HashEmbedder().dim, 512)

    def test_stemming_agrees_with_memory(self):
        # The stemmer is iterative: "preferred" -> "preferr" -> "prefer"
        # -> "pref", and "prefers" -> "prefer" -> "pref" — both land on
        # the same feature, which is the point. The two copies must
        # agree exactly, whatever the value is.
        self.assertEqual(_spine_stem("preferred"), _memory_stem("preferred"))
        self.assertEqual(_spine_stem("preferred"), "pref")
        self.assertEqual(_spine_stem("prefers"), "pref")
        self.assertEqual(tokenize("preferred running cats"),
                         ["pref", "run", "cat"])

    def test_spine_and_memory_hashing_agree_on_top_hit(self):
        docs = ["the quick brown fox jumps",
                "quantum physics lecture notes",
                "cooking pasta with tomatoes"]
        query = "quick brown fox"
        spine = HashEmbedder()
        mem = Embedder(provider="hashing", dimensions=512)
        q_spine = spine.embed([query])[0]
        q_mem = mem.embed(query)
        d_spine = spine.embed(docs)
        d_mem = [mem.embed(d) for d in docs]
        top_spine = max(range(len(docs)),
                        key=lambda i: cosine_sim(q_spine, d_spine[i]))
        top_mem = max(range(len(docs)),
                      key=lambda i: cosine_sim(q_mem, d_mem[i]))
        self.assertEqual(top_spine, 0)
        self.assertEqual(top_mem, 0)

    def test_mmr_backends_both_diversify(self):
        db, mgr = _memory()
        try:
            cands = [
                MemoryRecord(id="1", kind="fact",
                             content="cats are cute animals", score=0.9),
                MemoryRecord(id="2", kind="fact",
                             content="cats are adorable pets", score=0.85),
                MemoryRecord(id="3", kind="fact",
                             content="cats are lovely companions", score=0.8),
                MemoryRecord(id="4", kind="fact",
                             content="quantum entanglement explained",
                             score=0.7),
            ]
            for backend in ("vector", "token"):
                ordered = mgr._mmr_diversify("cats", cands, 2, 0.6,
                                             mmr_backend=backend)
                self.assertEqual(len(ordered), 2)
                # The diverse (quantum) record must surface in the top 2.
                self.assertIn("4", [r.id for r in ordered])
            # recall() threads the option through.
            mgr.remember("cats are cute animals", kind=MemoryKind.FACT)
            mgr.remember("cats are adorable pets", kind=MemoryKind.FACT)
            mgr.remember("quantum entanglement explained",
                         kind=MemoryKind.FACT)
            result = mgr.recall("cats", limit=2, diversify=0.6,
                                mmr_backend="token")
            self.assertEqual(len(result.records), 2)
        finally:
            db.close()


# ── M-17: SQLite cognition stores ────────────────────────────────────────

class M17CognitionTests(unittest.TestCase):
    def test_calibration_survives_restart(self):
        path = os.path.join(tempfile.mkdtemp(), "cog.db")
        db = Database(path)
        try:
            cal = CalibrationStore(db)
            cal.record("chat", "m1", 0.9, True)
            cal.record("chat", "m1", 0.8, False)
            fresh = CalibrationStore(db)
            self.assertEqual(len(fresh.records("chat", "m1")), 2)
            self.assertAlmostEqual(fresh.brier_score("chat", "m1"), 0.325)
            self.assertEqual(fresh.pairs(), [("chat", "m1")])
            self.assertTrue(db.table_exists("cog_calibration"))
        finally:
            db.close()

    def test_thinking_survives_restart(self):
        path = os.path.join(tempfile.mkdtemp(), "cog.db")
        db = Database(path)
        try:
            ts = ThinkingStore(TrajectoryStore(db))
            plan = ts.new_plan("test goal", ["step one", "step two"],
                               task_kind="test")
            ts.act(plan.id, 0, "tool", True, outcome="ok")
            ts.act(plan.id, 1, "tool", False, error="boom")
            fresh = ThinkingStore(TrajectoryStore(db))
            self.assertEqual(fresh.plan(plan.id).status, "running")
            self.assertEqual(len(fresh.acts(plan.id)), 2)
            out = fresh.remember(plan.id)
            self.assertEqual(out["trajectories_written"], 2)
            self.assertEqual(fresh.plan(plan.id).status, "done")
            self.assertTrue(db.table_exists("cog_plans"))
            self.assertTrue(db.table_exists("cog_acts"))
        finally:
            db.close()

    def test_calibration_zero_arg_still_works(self):
        cal = CalibrationStore()
        cal.record("t", "m", 0.5, True)
        self.assertEqual(len(cal.records()), 1)
        ts = ThinkingStore()
        plan = ts.new_plan("g", ["s"])
        self.assertEqual(ts.plan(plan.id).status, "planned")


if __name__ == "__main__":
    unittest.main()
