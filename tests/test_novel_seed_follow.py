"""Lightweight archive seed: record a novel from a link WITHOUT
ingesting it, then resume the full ingest later from the seed.

Cultivation Online is the case: 2,759 official chapters is far too
heavy to ingest just to register the follow, so the seed carries the
source URL, the chapter URL pattern, the official latest, and the
head of the unofficial continuation branch (2763).
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from nomorals.books.reader import StoryReader

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from nomorals.books import reader as reader_mod
from nomorals.books.novel_engine import NovelEngine
from nomorals.books.sources import (
    Chapter,
    FreeWebNovelAdapter,
    StoryMeta,
)

CHAPTER_URL = ("https://freewebnovel.com/novel/"
               "cultivation-online-novel/chapter-2759")
NOVEL_URL = ("https://freewebnovel.com/novel/"
             "cultivation-online-novel")
PATTERN = ("https://freewebnovel.com/novel/"
           "cultivation-online-novel/chapter-{n}")


class _SmallFakeAdapter:
    """Stand-in for freewebnovel with a 3-chapter story, so the
    resume path (seed -> full ingest) can be proven without the
    network or 2,759 chapters."""
    name = "freewebnovel"
    verified = True

    def novel(self, url):
        return StoryMeta(title="Cultivation Online", url=NOVEL_URL,
                         source=self.name, author="",
                         status="Ongoing", total_chapters=3)

    def chapter_list(self, novel_url, *, limit=0):
        out = [(n, f"Chapter {n}",
                f"{NOVEL_URL}/chapter-{n}") for n in range(1, 4)]
        return out[:limit] if limit else out

    def chapter_url(self, novel_url, number):
        return (f"{NOVEL_URL}/chapter-{number}"
                if 1 <= number <= 3 else "")

    def fetch_chapter(self, url):
        n = int(url.rsplit("-", 1)[-1])
        return Chapter(number=n, title=f"Chapter {n}", url=url,
                       paragraphs=[
                           f"Yuan crossed the sect yard at dawn in "
                           f"chapter {n}, his qi heavy in his sleeve.",
                           f'"Senior Bai is watching," Disciple Chu '
                           f"said in chapter {n}.",
                           "The old rule held: a cultivator cannot "
                           "borrow qi without paying it back in blood.",
                       ], source=self.name)


class _SeedCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.ctx = SimpleNamespace(
            db=None, settings=SimpleNamespace(workspace_dir=self.tmp),
            extras={})
        self.engine = NovelEngine(self.ctx)

    def test_adapter_resolves_chapter_link_offline(self):
        adapter = FreeWebNovelAdapter()
        self.assertEqual(adapter.novel_url(CHAPTER_URL), NOVEL_URL)
        self.assertEqual(adapter.novel_url(NOVEL_URL), NOVEL_URL)
        self.assertEqual(adapter.chapter_url_pattern(NOVEL_URL), PATTERN)
        self.assertEqual(adapter.chapter_url(NOVEL_URL, 2759),
                         CHAPTER_URL)

    def test_seed_from_chapter_link_no_fetch(self):
        # adapter.novel must never be called: patch it to explode
        with mock.patch.object(
                FreeWebNovelAdapter, "novel",
                side_effect=AssertionError("seed must not fetch")):
            result = self.engine.seed_follow(
                CHAPTER_URL, latest_chapter=2759,
                title="Cultivation Online", continuation_head=2763,
                note="unofficial continuation branch written outside "
                     "the engine")
        self.assertEqual(result["status"], "seeded")
        self.assertEqual(result["slug"], "cultivation-online")
        self.assertEqual(result["url"], NOVEL_URL)
        self.assertEqual(result["chapter_url_pattern"], PATTERN)
        self.assertEqual(result["official_latest"], 2759)
        self.assertEqual(result["ingested"], 0)
        self.assertEqual(result["continuation_head"], 2763)
        self.assertEqual(result["source"], "freewebnovel")

    def test_status_honesty_for_seed(self):
        self.engine.seed_follow(
            CHAPTER_URL, latest_chapter=2759,
            title="Cultivation Online", continuation_head=2763)
        st = self.engine.status("cultivation-online")
        self.assertTrue(st["seeded"])
        self.assertEqual(st["official_latest"], 2759)
        self.assertEqual(st["ingested"], 0)
        self.assertEqual(st["continuation_head"], 2763)
        self.assertEqual(st["continuation_head_external"], 2763)
        self.assertEqual(st["divergence_chapter"], 2760)
        self.assertFalse(st["complete"])
        self.assertEqual(st["bible_canon_chapters"], 0)
        seed = st["seed"]
        self.assertEqual(seed["url"], NOVEL_URL)
        self.assertEqual(seed["chapter_url_pattern"], PATTERN)

    def test_reseed_idempotent_and_never_wipes(self):
        self.engine.seed_follow(
            CHAPTER_URL, latest_chapter=2759,
            title="Cultivation Online", continuation_head=2763)
        again = self.engine.seed_follow(
            NOVEL_URL, latest_chapter=2760,
            title="Cultivation Online", continuation_head=2764,
            note="new official chapter + new continuation chapter")
        self.assertEqual(again["status"], "seeded")
        self.assertEqual(again["slug"], "cultivation-online")
        st = self.engine.status("cultivation-online")
        self.assertEqual(st["official_latest"], 2760)
        self.assertEqual(st["continuation_head"], 2764)
        self.assertEqual(st["ingested"], 0)
        self.assertEqual(len(self.engine.reader.following()), 1)

    def test_seed_without_latest_stays_honest(self):
        result = self.engine.seed_follow(NOVEL_URL)
        self.assertEqual(result["slug"], "cultivation-online")
        self.assertEqual(result["official_latest"], 0)
        st = self.engine.status("cultivation-online")
        self.assertEqual(st["official_latest"], 0)
        self.assertIsNone(st["continuation_head"])
        self.assertFalse(st["complete"])

    def test_resume_full_ingest_from_seed(self):
        self.engine.seed_follow(
            CHAPTER_URL, latest_chapter=2759,
            title="Cultivation Online", continuation_head=2763)
        orig = reader_mod.adapter_for_url
        reader_mod.adapter_for_url = lambda url: _SmallFakeAdapter()
        try:
            added = self.engine.add(NOVEL_URL)
        finally:
            reader_mod.adapter_for_url = orig
        self.assertEqual(added["status"], "followed")
        self.assertEqual(added["slug"], "cultivation-online")
        # small fake source: 3 official chapters ingested whole
        self.assertEqual(added["ingested"], 3)
        st = self.engine.status("cultivation-online")
        self.assertEqual(st["ingested"], 3)
        self.assertEqual(st["bible_canon_chapters"], 3)
        # the external continuation branch survives the ingest
        self.assertEqual(st["continuation_head"], 2763)
        self.assertEqual(st["continuation_head_external"], 2763)

    def test_seed_rejects_non_url(self):
        with self.assertRaises(Exception):
            self.engine.seed_follow("Cultivation Online",
                                    latest_chapter=2759)

    def test_seed_status_honest_blood_warlock(self):
        # Blood Warlock: last update 2023-12-31.  The freewebnovel
        # page states no status, but the story is marked completed
        # because its author died — the story itself is unfinished
        # and the user wants it continued.  The seed records the
        # mark AND the truth, never just "Ongoing" or just
        # "Completed".
        result = self.engine.seed_follow(
            "https://freewebnovel.com/novel/"
            "blood-warlock-succubus-partner-in-the-apocalypse-novel",
            latest_chapter=1356,
            title="Blood Warlock: Succubus Partner in the Apocalypse",
            status="completed",
            note="marked completed because the author died; the "
                 "story itself is unfinished — continuation wanted")
        self.assertEqual(
            result["slug"],
            "blood-warlock-succubus-partner-in-the-apocalypse")
        self.assertEqual(result["official_latest"], 1356)
        self.assertEqual(result["official_status"], "completed")
        self.assertIn("author died", result["seed_note"])
        self.assertEqual(result["ingested"], 0)
        self.assertIsNone(result["continuation_head"])
        st = self.engine.status(result["slug"])
        self.assertEqual(st["digest_coverage"]["digested"], 0)
        self.assertEqual(st["digest_coverage"]["total"], 1356)
        self.assertFalse(st["continuation_ready"])

    def test_digest_coverage_honest_for_seed(self):
        self.engine.seed_follow(
            CHAPTER_URL, latest_chapter=2759,
            title="Cultivation Online", continuation_head=2763)
        cov = self.engine.digest_coverage("cultivation-online")
        self.assertEqual(cov, {"slug": "cultivation-online",
                               "title": "Cultivation Online",
                               "total": 2759, "ingested": 0,
                               "digested": 0, "percent": 0.0,
                               "complete": False,
                               "continuation_ready": False})

    def test_digest_batch_progresses_to_complete(self):
        self.engine.seed_follow(
            CHAPTER_URL, latest_chapter=2759,
            title="Cultivation Online", continuation_head=2763)
        orig = reader_mod.adapter_for_url
        reader_mod.adapter_for_url = lambda url: _SmallFakeAdapter()
        try:
            first = self.engine.digest_batch("cultivation-online",
                                             chapters=2)
            self.assertEqual(first["ingested"], 2)
            self.assertEqual(first["digested"], 2)
            self.assertFalse(first["complete"])
            self.assertFalse(first["continuation_ready"])
            done = self.engine.digest_batch("cultivation-online",
                                            chapters=24)
            self.assertEqual(done["digested"], 3)
            self.assertTrue(done["complete"])
            self.assertTrue(done["continuation_ready"])
        finally:
            reader_mod.adapter_for_url = orig
        st = self.engine.status("cultivation-online")
        self.assertTrue(st["digest_coverage"]["complete"])
        self.assertTrue(st["continuation_ready"])
        # the external continuation branch survives the digest
        self.assertEqual(st["continuation_head"], 2763)


class _PandaCoCase(unittest.TestCase):
    def test_pandanovel_co_resolves_to_pandanovel_adapter(self):
        from nomorals.books.sources import (
            PandaNovelAdapter,
            adapter_for_url,
        )
        self.assertIn("pandanovel.co", PandaNovelAdapter().domains)
        adapter = adapter_for_url(
            "https://pandanovel.co/genre-all/sort-new/status-all/"
            "all-novel")
        self.assertEqual(adapter.name, "pandanovel")
        self.assertIsInstance(adapter, PandaNovelAdapter)

    def test_pandanovel_stays_unverified(self):
        from nomorals.books.sources import PandaNovelAdapter
        self.assertFalse(PandaNovelAdapter().verified)


if __name__ == "__main__":
    unittest.main()
