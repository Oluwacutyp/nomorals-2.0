"""Wiki god-tier corporation: index, lanes, recovery, learning, ops.

Standalone + speed proofs included: parallel import/index, indexed
search vs the old linear scan, concurrent editors losing nothing.
"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from types import SimpleNamespace

from nomorals.wiki import operations
from nomorals.wiki.index import build_index, get_index
from nomorals.wiki.learning import (
    department_learning_stats,
    reset_local_ledger,
)
from nomorals.wiki.links import backlinks_for, broken_links, orphan_pages
from nomorals.wiki.search import search_pages
from nomorals.wiki.store import WikiStore


class _Case(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="nm-wiki-gt-")
        self.home = Path(self._tmp.name)
        self.store = WikiStore(self.home / "wiki" / "wiki.json")
        reset_local_ledger()

    def tearDown(self) -> None:
        self._tmp.cleanup()


class TestConcurrency(_Case):
    def test_concurrent_creates_lose_nothing(self) -> None:
        errors: list[BaseException] = []

        def create_batch(n: int) -> None:
            try:
                store = WikiStore(self.store.path)
                for i in range(10):
                    store.create(f"Page {n}-{i}", f"body {n} {i}")
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=create_batch, args=(n,))
                   for n in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        fresh = WikiStore(self.store.path)
        self.assertEqual(len(fresh.list_pages()), 60)

    def test_external_write_is_seen(self) -> None:
        other = WikiStore(self.store.path)
        other.create("Elsewhere", "written by another instance")
        self.assertIsNotNone(self.store.get("elsewhere"))


class TestBatch(_Case):
    def test_batch_rolls_back_on_failure(self) -> None:
        self.store.create("Kept", "original")
        with self.assertRaises(ValueError):
            with self.store.batch():
                self.store.create("Doomed", "will roll back")
                raise ValueError("boom")
        self.assertIsNone(self.store.get("doomed"))
        self.assertIsNotNone(WikiStore(self.store.path).get("kept"))

    def test_create_many_is_atomic(self) -> None:
        with self.assertRaises(ValueError):
            self.store.create_many([
                {"title": "Good", "body": "fine"},
                {"title": "", "body": "bad"},
            ])
        self.assertEqual(self.store.list_pages(), [])

    def test_import_many_parallel_with_error_isolation(self) -> None:
        docs = [f"---\ntitle: Bulk {i}\ncategory: Bulk\n---\n\n"
                f"parallel lanes topic {i}" for i in range(40)]
        docs.insert(7, "no frontmatter at all")
        started = time.perf_counter()
        pages, errors = self.store.import_many(docs)
        elapsed = time.perf_counter() - started
        self.assertEqual(len(pages), 40)
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0]["index"], 7)
        self.assertLess(elapsed, 5.0)
        self.assertEqual(
            len(search_pages(self.store, "parallel lanes", limit=100)),
            40)


class TestIndex(_Case):
    def setUp(self) -> None:
        super().setUp()
        with self.store.batch():
            self.store.create(
                "Search Guide", "the inverted index ranks pages",
                type="guide", category="Core", tags=["search"],
                summary="ranking")
            self.store.create(
                "Cooking", "search your pantry for index cards",
                type="guide", category="Home", tags=["food"])
            self.store.create(
                "Index Internals", "postings and shards",
                type="reference", category="Core", tags=["search"])

    def test_ranking_contract_preserved(self) -> None:
        hits = search_pages(self.store, "index")
        # Title hit (Index Internals) > body hits; Cooking/Search
        # Guide both body-hit, title order breaks the tie.
        self.assertEqual(hits[0].slug, "index-internals")
        self.assertEqual({p.slug for p in hits},
                         {"search-guide", "cooking", "index-internals"})

    def test_filters_and_prefix(self) -> None:
        hits = search_pages(self.store, "index", category="Core")
        self.assertEqual({p.slug for p in hits},
                         {"search-guide", "index-internals"})
        hits = search_pages(self.store, "inde", prefix=True)
        self.assertTrue(hits)
        self.assertEqual(search_pages(self.store, "inde"), [])

    def test_index_cached_by_version(self) -> None:
        first = get_index(self.store)
        self.assertIs(first, get_index(self.store))
        self.store.create("New", "fresh page")
        self.assertIsNot(first, get_index(self.store))

    def test_related_and_duplicates(self) -> None:
        from nomorals.wiki.index import duplicate_pages, related_pages

        related = related_pages(self.store, "search-guide")
        self.assertTrue(related)
        self.store.create("Search Guide Copy",
                          "the inverted index ranks pages",
                          category="Core", tags=["search"])
        dupes = duplicate_pages(self.store, threshold=0.5)
        self.assertTrue(any(
            {d["a"], d["b"]} == {"search-guide", "search-guide-copy"}
            for d in dupes))

    def test_indexed_search_beats_linear_scan(self) -> None:
        store = WikiStore(self.home / "big" / "wiki.json")
        body = " ".join(f"token{i}" for i in range(400))
        with store.batch():
            for i in range(300):
                store.create(f"Doc {i}", f"{body} needle{i % 7}")
        index = build_index(store.list_pages())
        self.assertGreater(index.shards, 1)  # parallel shard build

        def linear(query: str) -> list:
            tokens = set(query.split())
            return [p for p in store.list_pages()
                    if tokens <= set(p.body.lower().split())]

        started = time.perf_counter()
        for _ in range(30):
            linear("token10 token20 needle3")
        linear_s = time.perf_counter() - started
        started = time.perf_counter()
        for _ in range(30):
            hits = search_pages(store, "token10 token20 needle3",
                                limit=100)
        indexed_s = time.perf_counter() - started
        self.assertTrue(hits)
        self.assertLess(indexed_s, linear_s)


class TestGraphAndOps(_Case):
    def test_graph_one_pass_reports(self) -> None:
        with self.store.batch():
            self.store.create("Overview", "see [[Guide]] and [[Ghost]]",
                              type="overview")
            self.store.create("Guide", "back to [[Overview]]")
            self.store.create("Lonely", "nothing links here")
        self.assertEqual(backlinks_for(self.store, "guide"),
                         ["overview"])
        self.assertEqual(broken_links(self.store),
                         [{"from": "overview", "target": "Ghost"}])
        self.assertEqual([p.slug for p in orphan_pages(self.store)],
                         ["lonely"])

    def test_health_doctor_repair(self) -> None:
        self.store.create("Overview", "root", type="overview",
                          category="Core", summary="s", tags=["t"])
        # Force a dangling parent behind the store's back.
        page = self.store.create("Child", "body", parent="overview")
        payload = json.loads(self.store.path.read_text())
        payload["pages"][page.slug]["parent"] = "ghost-parent"
        self.store.path.write_text(json.dumps(payload))
        store = WikiStore(self.store.path)
        report = operations.integrity_report(store)
        self.assertFalse(report["ok"])
        self.assertEqual(len(report["checks"]["dangling_parents"]), 1)
        result = operations.repair(store, fix_dangling_parents=True,
                                   rebuild_index=True)
        self.assertTrue(result["actions"])
        self.assertTrue(operations.integrity_report(store)["ok"])
        health = operations.health(store)
        self.assertEqual(health["status"], "ok")
        self.assertIn("pages", operations.render_health(store))
        doctor = operations.doctor(store)
        self.assertIn("next_actions", doctor)

    def test_move_rewrites_links_and_metadata(self) -> None:
        with self.store.batch():
            self.store.create("Overview", "see [[Guide]] /wiki/guide",
                              type="overview")
            self.store.create("Guide", "body", parent="overview")
        self.assertTrue(self.store.move("guide", "handbook"))
        overview = self.store.get("overview")
        self.assertIn("[[handbook]]", overview.body)
        self.assertIn("/wiki/handbook", overview.body)
        self.assertEqual(self.store.get("handbook").parent, "overview")
        self.assertTrue(self.store.update_metadata(
            "handbook", category="Core", tags=["a", "b"]))
        self.assertEqual(self.store.get("handbook").tags, ["a", "b"])
        with self.assertRaises(ValueError):
            self.store.update_metadata("handbook", bogus="x")


class TestRecovery(_Case):
    def test_corrupt_store_recovers_from_backup(self) -> None:
        self.store.create("First", "v1")
        self.store.create("Second", "v2")  # .bak now holds First
        self.store.path.write_text("{corrupt json")
        recovered = WikiStore(self.store.path)
        self.assertTrue(recovered.recovered_from_backup)
        self.assertIsNotNone(recovered.get("first"))
        quarantined = list(self.store.path.parent.glob("*.corrupt-*.json"))
        self.assertTrue(quarantined)

    def test_backup_restore_round_trip(self) -> None:
        self.store.create("Alpha", "one", category="Core")
        backup = self.store.backup(self.home / "backup.json")
        other = WikiStore(self.home / "other" / "wiki.json")
        result = other.restore(json.loads(backup.read_text()))
        self.assertEqual(result["total"], 1)
        with self.assertRaises(ValueError):
            other.restore({"nope": True})


class TestLearning(_Case):
    def test_success_and_failure_recorded_and_forwarded(self) -> None:
        fake = types.ModuleType("nomorals.core.department_learning")
        calls: list[tuple] = []
        fake.record_outcome = (  # type: ignore[attr-defined]
            lambda dept, action, success, **kw: calls.append(
                (dept, action, success)))
        fake.department_learning_stats = (  # type: ignore[attr-defined]
            lambda dept: {"department": dept, "fake": True})
        import nomorals.wiki.learning as learning

        original = sys.modules.get("nomorals.core.department_learning")
        sys.modules["nomorals.core.department_learning"] = fake
        learning._SHARED_CACHE = "unresolved"
        try:
            self.store.create("Learned", "body")
            with self.assertRaises(ValueError):
                self.store.create("", "no title")
            self.assertFalse(self.store.update("ghost", "x"))
            search_pages(self.store, "absent-token-xyz")
            stats = department_learning_stats()
        finally:
            if original is not None:
                sys.modules["nomorals.core.department_learning"] = original
            else:
                sys.modules.pop("nomorals.core.department_learning", None)
            learning._SHARED_CACHE = "unresolved"
        self.assertIn(("wiki", "create", True), calls)
        self.assertIn(("wiki", "create", False), calls)
        self.assertIn(("wiki", "update", False), calls)
        self.assertIn(("wiki", "search", False), calls)
        self.assertEqual(stats["shared_organ"], "connected")
        self.assertGreaterEqual(stats["totals"]["failure"], 3)


class TestStandaloneAndTool(_Case):
    def test_self_test_and_main(self) -> None:
        payload = operations.self_test(self.home / "standalone")
        self.assertTrue(payload["ok"])
        self.assertEqual(
            operations.main(["self-test", "--home",
                             str(self.home / "cli")]), 0)

    def test_tool_new_actions(self) -> None:
        from nomorals.tools import registry as tool_registry
        from nomorals.tools import wiki as wiki_tool

        reg = tool_registry.ToolRegistry(SimpleNamespace(
            settings=SimpleNamespace(home_path=self.home),
            db=None, router=None))
        wiki_tool.register(reg)
        call = reg._tools["wiki"].fn
        self.assertTrue(call(action="create", title="Guide",
                             body="search index body")["ok"])
        health = call(action="health")
        self.assertTrue(health["ok"])
        self.assertIn("health", health)
        self.assertTrue(call(action="related", slug="guide")["ok"])
        self.assertTrue(call(action="metadata", slug="guide",
                             category="Core")["ok"])
        self.assertTrue(call(action="move", slug="guide",
                             title="handbook")["ok"])
        self.assertTrue(call(action="audit")["ok"])
        self.assertTrue(call(action="learning")["ok"])
        self.assertTrue(call(action="export")["ok"])
        backup = call(action="backup",
                      path=str(self.home / "tool-backup.json"))
        self.assertTrue(backup["ok"])


if __name__ == "__main__":
    unittest.main()
