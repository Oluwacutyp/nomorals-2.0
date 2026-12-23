"""Recruitment god-tier corporation: pipeline, parallel scrape,
batch intake, funnel, recovery, learning, operations.

Standalone + speed proofs included: parallel scrape_all vs serial,
batch intake one-save, concurrent intakes losing nothing.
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

from nomorals.recruitment import operations
from nomorals.recruitment.learning import (
    department_learning_stats,
    reset_local_ledger,
)
from nomorals.recruitment.scraper import scrape_all, scrape_vacancy
from nomorals.recruitment.store import (
    PIPELINE_STAGES,
    RecruitmentError,
    RecruitmentStore,
)
from nomorals.recruitment.tiering import explain_candidate


class _Response:
    def __init__(self, text: str, ok: bool = True,
                 status: int = 200) -> None:
        self.text = text
        self.ok = ok
        self.status = status


class _SlowClient:
    """Fake source client with per-fetch latency (parallel proof)."""

    def __init__(self, feeds: dict[str, str], delay: float = 0.15):
        self.feeds = feeds
        self.delay = delay

    def get(self, url: str) -> _Response:
        time.sleep(self.delay)
        return _Response(self.feeds[url])


class _FlakyClient:
    """Fails twice, then serves — retry/backoff proof."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.calls = 0

    def get(self, url: str) -> _Response:
        self.calls += 1
        if self.calls < 3:
            raise ConnectionError("flaky source")
        return _Response(self.text)


def _feed(count: int, prefix: str = "c") -> str:
    return json.dumps({"candidates": [
        {"name": f"Candidate {prefix}-{i}",
         "email": f"{prefix}-{i}@example.invalid",
         "years": 5, "skills": ["python", "sql"],
         "cv_text": "Seasoned."} for i in range(count)]})


class _Case(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="nm-rec-gt-")
        self.home = Path(self._tmp.name)
        self.store = RecruitmentStore(
            self.home / "recruitment" / "vacancies.json")
        reset_local_ledger()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def vacancy(self, title: str = "Engineer", **kw) -> object:
        kw.setdefault("required_skills", ["python", "sql"])
        kw.setdefault("min_years", 3)
        return self.store.add_vacancy(title, "ExampleCo", **kw)


class TestPipeline(_Case):
    def test_stage_moves_notes_and_funnel(self) -> None:
        vac = self.vacancy()
        cand, is_new = self.store.add_candidate(
            vac.id, name="Ada", email="ada@example.invalid",
            years=6, skills=["python", "sql"], cv_text="CV")
        self.assertTrue(is_new)
        self.assertEqual(cand.stage, "intake")
        self.assertEqual(cand.tier, "A")
        for stage in ("screening", "shortlisted", "interview",
                      "offer", "hired"):
            moved = self.store.move_stage(cand.id, stage, note="go")
            self.assertEqual(moved.stage, stage)
        # Owner override: back from a terminal stage, always allowed.
        self.assertEqual(
            self.store.move_stage(cand.id, "interview").stage,
            "interview")
        noted = self.store.add_note(cand.id, "panel loved her")
        self.assertEqual(noted.history[-1]["event"], "note")
        funnel = self.store.funnel(vac.id)
        self.assertEqual(funnel["stage_counts"]["interview"], 1)
        self.assertEqual(funnel["total"], 1)
        with self.assertRaises(RecruitmentError):
            self.store.move_stage(cand.id, "limbo")
        self.assertEqual(PIPELINE_STAGES[0], "intake")

    def test_search_shortlist_update_remove(self) -> None:
        vac = self.vacancy()
        result = self.store.add_candidates(vac.id, [
            {"name": "Strong", "email": "s@example.invalid",
             "years": 8, "skills": ["JS", "python", "sql"],
             "cv_text": "deep"},
            {"name": "Weak", "email": "w@example.invalid",
             "years": 0, "skills": [], "cv_text": ""},
        ])
        self.assertEqual(len(result["new"]), 2)
        shortlist = self.store.shortlist(vac.id)
        self.assertEqual(shortlist[0].name, "Strong")
        found = self.store.search_candidates("strong", stage="intake")
        self.assertEqual([c.name for c in found], ["Strong"])
        weak = result["new"][1]
        updated = self.store.update_candidate(
            weak.id, skills=["python", "sql"], years=5,
            cv_text="now documented")
        self.assertIn(updated.tier, ("A", "B"))
        self.assertTrue(self.store.remove_candidate(weak.id))
        self.assertFalse(self.store.remove_candidate(weak.id))

    def test_skill_aliases_and_explain(self) -> None:
        vac = self.store.add_vacancy(
            "Frontend", "ExampleCo",
            required_skills=["JavaScript", "React"], min_years=2)
        cand, _ = self.store.add_candidate(
            vac.id, name="Jo", email="jo@example.invalid", years=4,
            skills=["JS", "reactjs"], cv_text="CV")
        explain = explain_candidate(cand, vac)
        self.assertEqual(explain["matched_skills"],
                         ["javascript", "react"])
        self.assertEqual(explain["missing_skills"], [])
        self.assertEqual(cand.tier, "A")

    def test_update_vacancy_retier(self) -> None:
        vac = self.vacancy()
        cand, _ = self.store.add_candidate(
            vac.id, name="Ada", email="ada@example.invalid",
            years=6, skills=["python"], cv_text="CV")
        before = cand.score
        self.store.update_vacancy(
            vac.id, required_skills=["python"], retier=True)
        after = self.store.get_candidate(cand.id)
        self.assertGreater(after.score, before)


class TestBatchAndConcurrency(_Case):
    def test_batch_intake_dedupe_and_errors(self) -> None:
        vac = self.vacancy()
        items = [{"name": f"P{i}", "email": f"p{i}@example.invalid",
                  "years": 4, "skills": ["python", "sql"],
                  "cv_text": "cv"} for i in range(50)]
        items.append(dict(items[0]))            # duplicate in batch
        items.append({"name": "", "email": "x@example.invalid"})
        started = time.perf_counter()
        result = self.store.add_candidates(vac.id, items, source="test")
        elapsed = time.perf_counter() - started
        self.assertEqual(len(result["new"]), 50)
        self.assertEqual(len(result["duplicates"]), 1)
        self.assertEqual(len(result["errors"]), 1)
        self.assertLess(elapsed, 5.0)
        self.assertEqual(self.store.stats(vac.id)["queue_depth"], 50)
        # Re-intake of the same batch: all duplicates, no growth.
        again = self.store.add_candidates(vac.id, items[:50])
        self.assertEqual(len(again["new"]), 0)
        self.assertEqual(len(again["duplicates"]), 50)

    def test_concurrent_intakes_lose_nothing(self) -> None:
        vac = self.vacancy()
        errors: list[BaseException] = []

        def intake(n: int) -> None:
            try:
                store = RecruitmentStore(self.store.path)
                for i in range(10):
                    store.add_candidate(
                        vac.id, name=f"T{n}-{i}",
                        email=f"t{n}-{i}@example.invalid",
                        years=4, skills=["python"], cv_text="cv")
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=intake, args=(n,))
                   for n in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        self.assertEqual(
            RecruitmentStore(self.store.path).stats(
                vac.id)["queue_depth"], 60)


class TestScrape(_Case):
    def test_scrape_all_parallel_beats_serial(self) -> None:
        feeds: dict[str, str] = {}
        vacancies = []
        for i in range(8):
            url = f"https://example.invalid/feed-{i}.json"
            feeds[url] = _feed(3, prefix=f"v{i}")
            vacancies.append(self.vacancy(
                f"Role {i}", source_url=url))
        client = _SlowClient(feeds, delay=0.15)
        started = time.perf_counter()
        results = scrape_all(self.store, client=client)
        parallel_s = time.perf_counter() - started
        self.assertEqual(len(results), 8)
        self.assertTrue(all(r["ok"] and r["new"] == 3
                            for r in results.values()))
        # Serial would be >= 8 * 0.15 = 1.2s of fetch latency alone.
        self.assertLess(parallel_s, 0.9)
        self.assertEqual(len(self.store.list_all_candidates()), 24)

    def test_scrape_retry_backoff_recovers(self) -> None:
        vac = self.vacancy(source_url="https://example.invalid/f.json")
        client = _FlakyClient(_feed(2))
        sleeps: list[float] = []
        result = scrape_vacancy(self.store, vac, client=client,
                                sleep=sleeps.append)
        self.assertTrue(result["ok"])
        self.assertEqual(result["attempts"], 3)
        self.assertEqual(len(sleeps), 2)
        self.assertLess(sleeps[0], sleeps[1])  # exponential backoff

    def test_scrape_failure_isolated_and_stamped(self) -> None:
        good = self.vacancy(
            "Good", source_url="https://example.invalid/good.json")
        bad = self.vacancy(
            "Bad", source_url="https://example.invalid/bad.json")

        class Client:
            def get(self, url: str) -> _Response:
                if "bad" in url:
                    return _Response("nope", ok=False, status=503)
                return _Response(_feed(1))

        results = scrape_all(self.store, client=Client())
        self.assertTrue(results[good.id]["ok"])
        self.assertFalse(results[bad.id]["ok"])
        self.assertIn("503", results[bad.id]["error"])
        stamped = self.store.get_vacancy(bad.id)
        self.assertEqual(stamped.last_scrape_result, "failed")


class TestOpsRecoveryLearning(_Case):
    def test_health_doctor_integrity(self) -> None:
        vac = self.vacancy(source_url="https://example.invalid/f.json")
        self.store.add_candidate(
            vac.id, name="Ada", email="ada@example.invalid",
            years=5, skills=["python", "sql"], cv_text="cv")
        health = operations.health(self.store)
        self.assertIn(health["status"], ("ok", "attention"))
        self.assertIn("Recruitment health",
                      operations.render_health(self.store))
        doctor = operations.doctor(self.store)
        self.assertIn("next_actions", doctor)
        report = operations.integrity_report(self.store)
        self.assertTrue(report["parallel"])
        self.assertIn("funnel", report["checks"])

    def test_corrupt_store_recovers_from_backup(self) -> None:
        self.vacancy("First")
        self.vacancy("Second")  # .bak holds First
        self.store.path.write_text("{corrupt")
        recovered = RecruitmentStore(self.store.path)
        self.assertEqual(
            [v.title for v in recovered.list_vacancies()], ["First"])
        self.assertTrue(recovered.recovered_from_backup)

    def test_backup_restore_and_duplicates(self) -> None:
        vac_a = self.vacancy("A")
        vac_b = self.vacancy("B")
        for vac in (vac_a, vac_b):
            self.store.add_candidate(
                vac.id, name="Shared Person",
                email="shared@example.invalid", years=5,
                skills=["python"], cv_text="cv")
        dupes = self.store.duplicate_people()
        self.assertEqual(len(dupes), 1)
        backup = self.store.backup(self.home / "backup.json")
        other = RecruitmentStore(self.home / "other" / "vacancies.json")
        totals = other.restore(json.loads(backup.read_text()),
                               replace=True)
        self.assertEqual(totals, {"vacancies": 2, "candidates": 2})

    def test_learning_success_and_failure_forwarded(self) -> None:
        fake = types.ModuleType("nomorals.core.department_learning")
        calls: list[tuple] = []
        fake.record_outcome = (  # type: ignore[attr-defined]
            lambda dept, action, success, **kw: calls.append(
                (dept, action, success)))
        fake.department_learning_stats = (  # type: ignore[attr-defined]
            lambda dept: {"department": dept, "fake": True})
        import nomorals.recruitment.learning as learning

        original = sys.modules.get("nomorals.core.department_learning")
        sys.modules["nomorals.core.department_learning"] = fake
        learning._SHARED_CACHE = "unresolved"
        try:
            vac = self.vacancy()
            self.store.add_candidate(
                vac.id, name="Ada", email="ada@example.invalid")
            with self.assertRaises(RecruitmentError):
                self.store.add_candidate("vac_missing", name="Ghost")
            stats = department_learning_stats()
        finally:
            if original is not None:
                sys.modules["nomorals.core.department_learning"] = original
            else:
                sys.modules.pop("nomorals.core.department_learning", None)
            learning._SHARED_CACHE = "unresolved"
        self.assertIn(("recruitment", "add_vacancy", True), calls)
        self.assertIn(("recruitment", "add_candidates", True), calls)
        self.assertIn(("recruitment", "add_candidates", False), calls)
        self.assertEqual(stats["shared_organ"], "connected")


class TestStandaloneAndTool(_Case):
    def test_self_test_and_main(self) -> None:
        payload = operations.self_test(self.home / "standalone")
        self.assertTrue(payload["ok"])
        self.assertEqual(
            operations.main(["self-test", "--home",
                             str(self.home / "cli")]), 0)

    def test_tool_new_actions(self) -> None:
        from nomorals.tools import recruitment as recruit_tool
        from nomorals.tools.registry import ToolRegistry

        reg = ToolRegistry(SimpleNamespace(
            settings=SimpleNamespace(home_path=self.home)))
        recruit_tool.register(reg)
        call = reg._tools["recruit"].fn
        added = call(action="add", title="Engineer",
                     employer="ExampleCo", skills="python,sql",
                     min_years="3")
        self.assertTrue(added["ok"])
        cand = call(action="candidate", vacancy=added["vacancy_id"],
                    name="Ada", email="ada@example.invalid",
                    years="6", skills="python,sql", cv="CV text")
        self.assertTrue(cand["ok"])
        staged = call(action="stage", candidate=cand["candidate_id"],
                      stage="interview", note="strong")
        self.assertTrue(staged["ok"])
        self.assertEqual(staged["stage"], "interview")
        self.assertTrue(call(action="funnel")["ok"])
        self.assertTrue(call(action="health")["ok"])
        self.assertTrue(call(action="shortlist",
                             vacancy=added["vacancy_id"])["ok"])
        self.assertTrue(call(action="search", query="ada")["ok"])
        self.assertTrue(call(action="explain",
                             candidate=cand["candidate_id"])["ok"])
        self.assertTrue(call(action="learning")["ok"])
        self.assertTrue(call(action="audit")["ok"])


if __name__ == "__main__":
    unittest.main()
