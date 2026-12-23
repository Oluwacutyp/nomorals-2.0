"""Wave 16 memory convergence — one canonical truth, no lost capability.

Pins: MemoryManager canonical with tiers/hybrid/total/deep as
strategies inside it; storage + wisdom vector stores as backends
under the one embedder-space contract; shadow _MemoryDBs as named
namespaces with provenance; backwards-compatible aliases throughout.
"""

from __future__ import annotations

import os
import tempfile
import unittest

from nomorals.memory import (
    MemoryManager,
    NamespaceDB,
    SpaceMismatchError,
    StorageVectorBackend,
    WisdomVectorBackend,
    adapt_vector_backend,
    canonical_surface,
    normalize_strategy,
    registered_namespaces,
    space_matches,
    strategy_names,
)
from nomorals.memory.spaces import (
    assert_space_compatible,
    is_untagged,
    make_space,
    space_compatible,
)
from nomorals.memory.vector_backends import LegacyStoreBackend
from nomorals.storage.db import Database
from nomorals.storage.vectors import VectorStore


class _Context:
    def __init__(self, db):
        self.db = db
        self.settings = None
        self.router = None


def _manager(**kw):
    db = Database(":memory:")
    db.migrate()
    kw.setdefault("vector_backend", "legacy")
    return MemoryManager(_Context(db), **kw), db


class SpaceContractTests(unittest.TestCase):
    def test_untagged_rows_stay_recallable(self):
        self.assertTrue(space_matches("", "hashing:ngram2:512"))
        self.assertTrue(space_matches("default", "hashing:ngram2:512"))
        self.assertTrue(is_untagged("default"))

    def test_cross_space_never_matches(self):
        self.assertFalse(space_matches("hashing:ngram2:512",
                                       "router:x:y:512"))
        self.assertFalse(space_compatible("a:1", "b:1"))
        self.assertTrue(space_compatible("a:1", "a:1"))
        self.assertTrue(space_matches("anything", ""))  # untracked caller

    def test_assert_names_both_spaces(self):
        with self.assertRaises(SpaceMismatchError) as ctx:
            assert_space_compatible("wisdom:hashing:m:512", "hashing:x:512")
        self.assertIn("wisdom:hashing:m:512", str(ctx.exception))
        assert_space_compatible("wisdom:hashing:m:512", "")  # adopts
        assert_space_compatible("wisdom:hashing:m:512", "default")

    def test_make_space_one_format(self):
        self.assertEqual(make_space("wisdom", "hashing", "", 512),
                         "wisdom:hashing:512")


class StrategyRegistryTests(unittest.TestCase):
    def test_strategies_and_aliases(self):
        self.assertEqual(strategy_names(),
                         ["canonical", "tiers", "hybrid", "total", "deep"])
        self.assertEqual(normalize_strategy("two-tier"), "tiers")
        self.assertEqual(normalize_strategy("cross-chat"), "total")
        self.assertEqual(normalize_strategy(""), "canonical")
        with self.assertRaises(ValueError):
            normalize_strategy("telepathy")

    def test_canonical_surface(self):
        surface = canonical_surface()
        self.assertIn("MemoryManager", surface["canonical"]["recall"])
        self.assertEqual(set(surface["strategies"]),
                         set(strategy_names()))


class ManagerStrategyTests(unittest.TestCase):
    def setUp(self):
        self.memory, self.db = _manager()
        self.fact = self.memory.remember(
            "Stephanie prefers direct answers", kind="fact",
            source="owner")
        self.event = self.memory.remember(
            "Yesterday Stephanie asked about direct answers",
            kind="episode", source="owner")

    def tearDown(self):
        self.db.close()

    def test_canonical_default_unchanged(self):
        result = self.memory.recall("direct answers", limit=5)
        self.assertEqual(result.strategy, "canonical")
        self.assertTrue(result.records)

    def test_tiers_strategy_facts_first(self):
        result = self.memory.recall("what does Stephanie prefer",
                                    limit=5, strategy="tiers")
        self.assertEqual(result.strategy, "tiers")
        self.assertTrue(result.strategy_result["facts_first"])
        self.assertEqual(result.records[0].id, self.fact)

    def test_tiers_strategy_temporal_events_first(self):
        result = self.memory.recall("what happened yesterday",
                                    limit=5, strategy="two-tier")
        self.assertFalse(result.strategy_result["facts_first"])
        self.assertEqual(result.records[0].id, self.event)

    def test_hybrid_strategy_fuses_lanes(self):
        result = self.memory.recall("direct answers", limit=5,
                                    strategy="hybrid")
        self.assertEqual(result.strategy, "hybrid")
        self.assertTrue(result.records)
        self.assertIn("fused_hits", result.strategy_result)

    def test_deep_strategy(self):
        result = self.memory.recall("direct answers", limit=5,
                                    strategy="deep")
        self.assertEqual(result.strategy, "deep")
        self.assertTrue(result.records)

    def test_total_strategy_scope_checked(self):
        self.memory.remember("secret project falcon launch codes",
                             kind="fact", source="owner",
                             scope="project:falcon")
        scoped = self.memory.recall("falcon launch", limit=5,
                                    strategy="total",
                                    scope="project:other")
        self.assertEqual(scoped.strategy, "total")
        self.assertNotIn("falcon launch codes",
                         " ".join(scoped.texts))
        own = self.memory.recall("falcon launch", limit=5,
                                 strategy="total",
                                 scope="project:falcon")
        self.assertIn("falcon launch codes", " ".join(own.texts))

    def test_recall_strategy_dict_shape(self):
        out = self.memory.recall_strategy("hybrid", "direct answers",
                                          limit=3)
        self.assertEqual(out["strategy"], "hybrid")
        self.assertTrue(out["texts"])

    def test_unknown_strategy_teaches(self):
        with self.assertRaises(ValueError):
            self.memory.recall("x", strategy="telepathy")

    def test_scoped_namespace_view(self):
        view = self.memory.scoped("character:zara",
                                  purpose="character memory")
        rid = view.remember("Zara promised to call tomorrow",
                            kind="episode")
        record = self.memory.get(rid)
        self.assertEqual(record.metadata["namespace"]["name"],
                         "character:zara")
        self.assertTrue(view.recall("Zara promised").records)
        other = self.memory.scoped("character:other")
        self.assertNotIn(rid,
                         [r.id for r in other.recall("Zara promised",
                                                     limit=10).records
                          if "scope:character:zara" in (r.tags or "")])
        self.assertEqual(view.provenance()["name"], "character:zara")

    def test_convergence_report_and_dashboard(self):
        report = self.memory.convergence_report()
        self.assertEqual(report["active"]["vector_backend"], "legacy")
        self.assertIn("convergence", self.memory.dashboard())


class BackendAdaptationTests(unittest.TestCase):
    def test_storage_store_adapts(self):
        db = Database(":memory:")
        db.migrate()
        try:
            store = VectorStore(db)
            backend = adapt_vector_backend(store)
            self.assertIsInstance(backend, LegacyStoreBackend)
            self.assertIs(StorageVectorBackend, LegacyStoreBackend)
            backend.put([1.0, 0.0], "rec1", space="hashing:ngram2:2")
            hits = backend.search([1.0, 0.0], space="hashing:ngram2:2")
            self.assertEqual([h.owner_id for h in hits], ["rec1"])
            self.assertEqual(
                backend.search([1.0, 0.0], space="other:space:2"), [])
        finally:
            db.close()

    def test_manager_accepts_store_instance(self):
        db = Database(":memory:")
        db.migrate()
        try:
            memory = MemoryManager(_Context(db),
                                   vector_backend=VectorStore(db))
            rid = memory.remember("adapted backend memory",
                                  source="owner")
            self.assertIn(rid, [r.id for r in
                                memory.recall("adapted backend").records])
        finally:
            db.close()

    def test_unadaptable_store_teaches(self):
        with self.assertRaises(TypeError):
            adapt_vector_backend(object())


class WisdomBackendTests(unittest.TestCase):
    def setUp(self):
        from nomorals.wisdom.embeddings import HashEmbedBackend
        from nomorals.wisdom.vectorstore import open_index
        self.tmp = tempfile.TemporaryDirectory()
        self.backend_embedder = HashEmbedBackend()
        self.index = open_index(os.path.join(self.tmp.name, "w.db"),
                                self.backend_embedder)

    def tearDown(self):
        self.index.close()
        self.tmp.cleanup()

    def test_space_identity_includes_model(self):
        self.assertEqual(self.index.space,
                         "wisdom:hashing:hash-trigram-512:512")
        self.assertEqual(self.backend_embedder.space, self.index.space)
        self.assertEqual(self.backend_embedder.last_space,
                         self.index.space)
        # Historical surface preserved: backend_name is the key.
        self.assertEqual(self.index.backend_name, "hashing")
        self.assertEqual(self.index.identity,
                         "hashing:hash-trigram-512")

    def test_backend_contract_and_space_enforcement(self):
        backend = adapt_vector_backend(self.index)
        self.assertIsInstance(backend, WisdomVectorBackend)
        vec = self.backend_embedder.embed_one("wisdom passage alpha")
        key = backend.put(vec, "rec1", space=self.index.space)
        hits = backend.search(vec, space=self.index.space)
        self.assertEqual([h.owner_id for h in hits], ["rec1"])
        # Cross-space: write refused fast, search has no comparables.
        with self.assertRaises(SpaceMismatchError):
            backend.put(vec, "rec2", space="hashing:ngram2:512")
        self.assertEqual(backend.search(vec, space="hashing:ngram2:512"),
                         [])
        # Untagged write adopts the pinned space.
        backend.put(vec, "rec3")
        self.assertEqual(backend.count(), 2)
        self.assertEqual(backend.delete(key), 1)
        self.assertEqual(backend.delete_owner("rec3"), 1)
        self.assertEqual(backend.count(), 0)

    def test_index_delete_and_space_search(self):
        vec = self.backend_embedder.embed_one("deletable passage")
        self.index.upsert("k1", vec, space=self.index.space)
        self.assertEqual(self.index.search(vec, space="other:1"), [])
        self.assertEqual(self.index.delete("k1"), 1)
        self.assertEqual(self.index.delete("k1"), 0)

    def test_model_swap_same_dim_refuses(self):
        from nomorals.wisdom.embeddings import HashEmbedBackend
        from nomorals.wisdom.errors import VectorStoreError
        from nomorals.wisdom.vectorstore import open_index
        path = os.path.join(self.tmp.name, "w.db")
        self.index.close()
        other = HashEmbedBackend(model="different-model-same-dim")
        with self.assertRaises(VectorStoreError):
            open_index(path, other)
        self.index = open_index(path, HashEmbedBackend())

    def test_legacy_key_only_store_migrates(self):
        from nomorals.wisdom.vectorstore import VectorIndex
        path = os.path.join(self.tmp.name, "legacy.db")
        legacy = VectorIndex(path, backend_name="hashing", dim=512)
        vec = self.backend_embedder.embed_one("legacy passage")
        legacy.upsert("k1", vec)
        legacy.close()
        from nomorals.wisdom.embeddings import HashEmbedBackend
        from nomorals.wisdom.vectorstore import open_index
        migrated = open_index(path, HashEmbedBackend())
        try:
            self.assertEqual(migrated.space,
                             "wisdom:hashing:hash-trigram-512:512")
            self.assertEqual(migrated.count(), 1)
            self.assertEqual(migrated._get_meta("migrated_from"),
                             "hashing")
        finally:
            migrated.close()
        # Legacy key-only caller still opens the migrated store.
        again = VectorIndex(path, backend_name="hashing", dim=512)
        try:
            self.assertEqual(again.count(), 1)
            self.assertEqual(again.space,
                             "wisdom:hashing:hash-trigram-512:512")
        finally:
            again.close()


class NamespaceTests(unittest.TestCase):
    def test_namespace_db_provenance_and_registry(self):
        with NamespaceDB("test.ns", purpose="proof",
                         created_by="tests") as db:
            db.execute("CREATE TABLE t (id TEXT)")
            db.execute("INSERT INTO t VALUES ('a')")
            self.assertEqual(db.query_one("SELECT id FROM t")["id"], "a")
            prov = db.provenance()
            self.assertEqual(prov["name"], "test.ns")
            self.assertEqual(prov["tables"], {"t": 1})
            self.assertIn("test.ns",
                          [p["name"] for p in registered_namespaces()])
        self.assertNotIn("test.ns",
                         [p["name"] for p in registered_namespaces()])

    def test_anonymous_namespace_refused(self):
        with self.assertRaises(ValueError):
            NamespaceDB("")

    def test_organs_memory_db_is_namespace(self):
        from nomorals import organs
        db = organs._MemoryDB()
        try:
            self.assertIsInstance(db, NamespaceDB)
            self.assertEqual(db.namespace.name, "organs.qa")
            self.assertTrue(db.provenance()["purpose"])
        finally:
            db.close()

    def test_anime_memory_db_is_namespace(self):
        from nomorals.anime import department as dept
        db = dept._MemoryDB()
        try:
            self.assertIsInstance(db, NamespaceDB)
            self.assertEqual(db.namespace.name, "anime.favorites")
        finally:
            db.close()

    def test_character_memory_namespace(self):
        from nomorals.characters.memory import CharacterMemory

        class Char:
            id = "zara"
            memory = []

            def recall(self, query, limit=5):
                return []

        db = Database(":memory:")
        db.migrate()
        try:
            mem = CharacterMemory.for_character(Char(), db)
            self.assertTrue(mem.deep)
            self.assertEqual(mem.namespace, "character:zara")
            self.assertEqual(mem.provenance()["name"], "character:zara")
            mem.remember("Zara promised to call tomorrow")
            self.assertTrue(any("Zara promised" in t
                                for t in mem.recall("Zara promised")))
        finally:
            db.close()


class TwoTierAttachTests(unittest.TestCase):
    def test_attach_and_strategy_extras(self):
        from nomorals.memory.tiers import TwoTierMemory
        memory, db = _manager()
        tier_db = Database(":memory:")
        try:
            tiers = TwoTierMemory(db=tier_db)
            tiers.attach_to(memory)
            self.assertIs(memory.two_tier, tiers)
            self.assertEqual(tiers.provenance()["namespace"],
                             "memory.tiers")
            memory.remember("owner likes tea", kind="fact",
                            source="owner")
            result = memory.recall("what does owner like", limit=5,
                                   strategy="tiers")
            self.assertTrue(result.strategy_result["two_tier_attached"])
            self.assertIn("tier_texts", result.strategy_result)
        finally:
            tier_db.close()
            db.close()


if __name__ == "__main__":
    unittest.main()
