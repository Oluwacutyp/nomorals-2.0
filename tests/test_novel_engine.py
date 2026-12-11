"""Novel continuation engine core — end to end, fake adapter, no model.

A generic invented fixture novel (cultivation realms, sects, quests)
exercises the whole surface: search disambiguation (never a blind
pick), add by pick/URL, import, analyze, style profile, directions,
arc + completion planning, QA-gated writing with the anti-repetition
gate, reading across the seam, new official releases + reconcile,
completed-novel sequels, shared universes, original stories with
unending tension management, human-likeness rework and reader
feedback.  Heuristic floor only — no model answers in these tests.
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from nomorals.books import reader as reader_mod
from nomorals.books.novel_engine import NovelEngine, _containment, _shingles
from nomorals.books.reader import StoryReader
from nomorals.books.sources import Chapter, SearchHit, StoryMeta

_SETTINGS = [
    ("the bamboo training yard", "a cracked spirit stone"),
    ("the mist market", "a vial of ember dew"),
    ("the frozen waterfall", "an ironwood token"),
    ("the sect library steps", "a torn meridian chart"),
    ("the ash plains", "a black prayer bead"),
    ("the moonlit ferry dock", "a silver hairpin"),
    ("the thunder gorge", "a copper bell"),
    ("the jade quarry", "a vein of spirit jade"),
]


def _chapter_paras(n: int, hero: str = "Lin Feng",
                   friend: str = "Mei Lan",
                   elder: str = "Elder Zhao") -> list[str]:
    place, obj = _SETTINGS[(n - 1) % len(_SETTINGS)]
    realm = ["Qi Gathering", "Foundation Establishment",
             "Core Formation"][min(2, (n - 1) // 3)]
    return [
        f"{hero} crossed {place} at dawn in chapter {n}, {obj} "
        f"heavy in his sleeve. The {realm} realm qi in his meridians "
        f"turned slow and hot, like soup coming to a boil.",
        f'"You are late again," {friend} said. "The sect elders '
        f'counted the bells twice." She did not look up from the '
        f"ledger, but her brush had stopped moving.",
        f"[Quest: Reach the {realm} peak and claim the Ember "
        f"Heart before the sect trial ends]",
        f"The old rule held in the Ember Sect: a cultivator cannot "
        f"borrow qi from a stronger realm without paying it back in "
        f"blood. {elder} had carved that warning over the gate "
        f"himself, in the year of the long drought.",
        f"{hero} bowed to {elder} and kept his face empty. Inside, "
        f"the ember in his dantian pulsed once, twice, answering "
        f"something far below {place} that nobody else could hear. "
        f"Was it calling him, or warning him?",
        f'"Then we climb tonight," {hero} said. {friend} finally '
        f'looked up. "Tonight the trial wardens change shifts. '
        f'If the Ember Heart wakes before we reach it, {hero}, '
        f'we are both finished."',
    ]


class _Novel:
    def __init__(self, title, author, total, status="Ongoing",
                 hero="Lin Feng", friend="Mei Lan", elder="Elder Zhao"):
        self.title, self.author, self.total = title, author, total
        self.status, self.hero = status, hero
        self.friend, self.elder = friend, elder


class _FakeAdapter:
    name = "fakeweb"
    verified = True

    def __init__(self):
        self.novels = {
            "ember-realm-online": _Novel(
                "Ember Realm Online", "Author A", 6),
            "ember-realm-reborn": _Novel(
                "Ember Realm Online Reborn", "Author B", 3),
            "finished-saga": _Novel(
                "The Finished Saga", "Author C", 4, status="Completed",
                hero="Quinn Vale", friend="Mara Quinn",
                elder="Elder Bram"),
            "sibling-saga": _Novel(
                "The Sibling Saga", "Author A", 4,
                hero="Mira Solace", friend="Tomas Reed",
                elder="Elder Bram"),
        }

    def _novel(self, url):
        key = url.rstrip("/").split("/novel/")[-1].split("/")[0]
        return key, self.novels[key]

    def novel(self, url):
        _key, novel = self._novel(url)
        return StoryMeta(title=novel.title, url=url, source=self.name,
                         author=novel.author, synopsis="A saga.",
                         status=novel.status,
                         total_chapters=novel.total)

    def chapter_list(self, novel_url, *, limit=0):
        key, novel = self._novel(novel_url)
        out = [(n, f"Chapter {n}", f"https://fake/novel/{key}/ch/{n}")
               for n in range(1, novel.total + 1)]
        return out[:limit] if limit else out

    def chapter_url(self, novel_url, number):
        key, novel = self._novel(novel_url)
        return (f"https://fake/novel/{key}/ch/{number}"
                if 1 <= number <= novel.total else "")

    def fetch_chapter(self, url):
        key, novel = self._novel(url)
        n = int(url.rsplit("/", 1)[-1])
        return Chapter(
            number=n, title=f"Chapter {n}", url=url,
            paragraphs=_chapter_paras(n, novel.hero, novel.friend,
                                      novel.elder),
            prev_url=f"https://fake/novel/{key}/ch/{n-1}" if n > 1 else "",
            next_url=(f"https://fake/novel/{key}/ch/{n+1}"
                      if n < novel.total else ""),
            source=self.name)


_FAST = {"sync_chapters": 3, "list_limit": 3, "pause_s": 0.0,
         "timeout": 5.0}


class _EngineCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.ctx = SimpleNamespace(
            db=None, settings=SimpleNamespace(workspace_dir=self.tmp),
            extras={})
        self.adapter = _FakeAdapter()
        self._orig_adapter = reader_mod.adapter_for_url
        self._orig_search = reader_mod.search_all
        self._orig_profile = StoryReader._profile
        reader_mod.adapter_for_url = lambda url: self.adapter
        StoryReader._profile = lambda self: dict(_FAST)

        def fake_search(query, limit=10, sources=None):
            hits = [
                SearchHit(title="Ember Realm Online",
                          url="https://fake/novel/ember-realm-online",
                          source="fakeweb", author="Author A"),
                SearchHit(title="Ember Realm Online Reborn",
                          url="https://fake/novel/ember-realm-reborn",
                          source="fakeweb", author="Author B"),
                SearchHit(title="Ember Realm Online",
                          url="https://fake/novel/ember-realm-online",
                          source="othersite", author="Author A"),
            ]
            return hits[:limit]

        reader_mod.search_all = fake_search
        self.engine = NovelEngine(self.ctx)

    def tearDown(self):
        reader_mod.adapter_for_url = self._orig_adapter
        reader_mod.search_all = self._orig_search
        StoryReader._profile = self._orig_profile

    def add_main(self):
        result = self.engine.add("https://fake/novel/ember-realm-online")
        self.assertEqual(result["status"], "followed")
        return result["slug"]


class TestSearchAddAnalyseWrite(_EngineCase):
    def test_disambiguation_never_blind_picks_then_pick_follows(self):
        found = self.engine.search("Ember Realm")
        titles = [c["title"] for c in found["candidates"]]
        # same title+author on two sources deduped; similar title kept
        self.assertEqual(titles.count("Ember Realm Online"), 1)
        self.assertIn("Ember Realm Online Reborn", titles)
        self.assertTrue(all("score" in c and "latest_chapter" in c
                            for c in found["candidates"]))
        result = self.engine.add("Ember Realm")
        self.assertEqual(result["status"], "candidates")
        self.assertEqual(self.engine.reader.following(), [])
        picked = self.engine.add(
            "Ember Realm",
            pick="https://fake/novel/ember-realm-online", user="owner")
        self.assertEqual(picked["status"], "followed")
        self.assertEqual(picked["official_latest"], 6)
        self.assertEqual(picked["ingested"], 6)

    def test_full_flow_analyze_plan_write_read_status(self):
        slug = self.add_main()
        analysis = self.engine.analyze(slug)
        for field in ("themes", "trajectory", "building_toward",
                      "suspense_structure", "setups_awaiting_payoff",
                      "character_motivations", "power_dynamics",
                      "style_profile"):
            self.assertIn(field, analysis)
        self.assertTrue(analysis["character_motivations"])
        profile = self.engine.style_profile(slug)
        self.assertEqual(profile["chapters_sampled"], 6)
        self.assertGreater(profile["aggregate"]["dialogue_ratio"], 0)
        self.assertIn("sentence_cv", profile["human_ranges"])
        self.assertIn("pacing_curve", profile)

        directions = self.engine.directions(slug)["directions"]
        self.assertEqual(directions[0]["id"], "faithful")
        self.assertEqual({d["id"] for d in directions},
                         {"faithful", "climax", "character", "world",
                          "twist"})

        plan = self.engine.plan_arc(slug, chapters=4)
        briefs = plan["arc"]["briefs"]
        self.assertEqual([b["number"] for b in briefs], [7, 8, 9, 10])
        for brief in briefs:
            self.assertTrue(brief["beat"])
            self.assertIn("setup_paid_or_advanced", brief["evidence"])
            self.assertIn("motivation_advanced", brief["evidence"])

        written = self.engine.write(slug, n=2, words=300)
        chapters = written["chapters"]
        self.assertEqual([c["number"] for c in chapters], [7, 8])
        for chapter in chapters:
            self.assertEqual(chapter["qa"]["verdict"], "pass",
                             chapter["qa"]["reasons"])
            self.assertIn("human_likeness", chapter["qa"]["scores"])
            self.assertIn("style_before", chapter["qa"])
            self.assertIn("style_after", chapter["qa"])
            header = open(chapter["path"], encoding="utf-8").read()
            self.assertIn("Devon continuation", header)
            self.assertIn("direction: faithful", header)
            self.assertIn("base official chapter: 6", header)
        # anti-repetition regression: consecutive chapters must not
        # substantially repeat (the old composer shared 36-55%)
        overlap = _containment(_shingles(chapters[0]["text"]),
                               _shingles(chapters[1]["text"]))
        self.assertLessEqual(overlap, 0.35)
        self.assertNotEqual(chapters[0]["text"].split(".")[0],
                            chapters[1]["text"].split(".")[0])
        self.assertIn("total_s", written["timings"])

        status = self.engine.status(slug)
        self.assertEqual(status["official_latest"], 6)
        self.assertEqual(status["continuation_head"], 8)
        self.assertEqual(status["continuation_count"], 2)
        self.assertEqual(status["bible_canon_chapters"], 6)
        self.assertIsNone(status["divergence_chapter"])
        self.assertEqual(status["official_status"], "ongoing")

        read = self.engine.read(slug, chapter=7, user="alice")
        self.assertEqual(read["kind"], "continuation")
        nxt = self.engine.read(slug, user="alice")
        self.assertEqual(nxt["number"], 8)
        caught = self.engine.read(slug, user="alice")
        self.assertEqual(caught["status"], "caught_up")
        # another user has their own position
        first = self.engine.read(slug, user="bob")
        self.assertEqual((first["number"], first["kind"]), (1, "official"))

    def test_qa_rework_repeat_and_tells_never_ship(self):
        slug = self.add_main()
        self.engine.plan_arc(slug, chapters=3)
        original_generate = self.engine._generate_chapter
        calls = {"n": 0}
        previous = self.engine.reader.chapter_text(slug, 6)

        def bad_first(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                # a verbatim repeat of the last official chapter,
                # laced with AI tells — must fail QA and be reworked
                return previous + (
                    "\n\nIt is important to note that little did he "
                    "know, in that moment, everything changed. "
                    "Furthermore, moreover, the tapestry of fate "
                    "delved into a mix of emotions. In the end, what "
                    "mattered was the lesson he learned that sometimes "
                    "love conquers all.")
            return original_generate(*args, **kwargs)

        self.engine._generate_chapter = bad_first
        written = self.engine.write(slug, n=1, words=300)
        chapter = written["chapters"][0]
        self.assertGreaterEqual(chapter["qa"]["attempts"], 2)
        self.assertEqual(chapter["qa"]["verdict"], "pass",
                         chapter["qa"]["reasons"])
        self.assertLessEqual(chapter["qa"]["scores"]["repetition"], 0.35)
        self.assertGreater(
            chapter["qa"]["human_after"]["score"],
            chapter["qa"]["human_before"]["score"])


class TestReleasesReconcile(_EngineCase):
    def test_new_official_release_diverges_and_reconciles(self):
        slug = self.add_main()
        self.engine.write(slug, n=2, words=300)
        self.adapter.novels["ember-realm-online"].total = 8
        check = self.engine.check_releases(slug)
        self.assertEqual(check["official_latest"], 8)
        self.assertEqual(check["new_chapters"], [7, 8])
        self.assertEqual(check["divergence_chapter"], 7)
        # continuations untouched by the check
        self.assertEqual(self.engine.status(slug)["continuation_count"], 2)

        report = self.engine.reconcile(slug, mode="keep_both")
        self.assertEqual(report["status"], "reconciled")
        self.assertEqual(report["bible_canon_chapters"], 8)
        self.assertTrue(report["timeline"].startswith("timeline-6"))
        archived = self.engine.read(slug, chapter=7,
                                    timeline=report["timeline"])
        self.assertEqual(archived["kind"], "continuation")
        self.assertTrue(archived["text"])
        status = self.engine.status(slug)
        self.assertEqual(status["official_latest"], 8)
        self.assertEqual(status["bible_canon_chapters"], 8)
        self.assertIsNone(status["continuation_head"])
        # next write anchors at the new official end
        written = self.engine.write(slug, n=1, words=300)
        self.assertEqual(written["chapters"][0]["number"], 9)


class TestImportCompletedUniverse(_EngineCase):
    def test_import_text_is_continuable(self):
        text = "\n\n".join(
            f"Chapter {n}\n\n" + "\n\n".join(_chapter_paras(n))
            for n in (1, 2, 3))
        result = self.engine.import_text("Pasted Ember Tale", text,
                                         author="Someone")
        self.assertEqual(result["status"], "imported")
        self.assertEqual(result["official_latest"], 3)
        written = self.engine.write(result["slug"], n=1, words=300)
        self.assertEqual(written["chapters"][0]["number"], 4)

    def test_completed_novel_sequel(self):
        result = self.engine.add("https://fake/novel/finished-saga")
        slug = result["slug"]
        status = self.engine.status(slug)
        self.assertEqual(status["official_status"], "completed")
        self.assertTrue(status["sequel"])
        directions = self.engine.directions(slug)
        self.assertTrue(directions["sequel"])
        self.assertIn("Sequel", directions["directions"][0]["label"])
        written = self.engine.write(slug, n=1, words=300)
        self.assertEqual(written["chapters"][0]["number"], 5)

    def test_shared_universe_sibling_cast_consulted(self):
        slug = self.add_main()
        sibling = self.engine.add(
            "https://fake/novel/sibling-saga")["slug"]
        linked = self.engine.link_universe(
            [slug, sibling], name="Ember Universe")
        self.assertEqual(set(linked["members"]), {slug, sibling})
        universe = self.engine.universe(slug)
        self.assertEqual(universe["name"], "Ember Universe")
        context = self.engine._universe_context(slug)
        cast_names = [c["name"] for c in context["cast"]]
        self.assertIn("Mira Solace", cast_names)
        directions = self.engine.directions(slug)["directions"]
        character = next(d for d in directions if d["id"] == "character")
        self.assertIn("Mira Solace", character["summary"])
        plan = self.engine.plan_arc(slug, chapters=2)
        self.assertTrue(any(b["universe_cast"]
                            for b in plan["arc"]["briefs"]))


class TestOriginalCompletionUnending(_EngineCase):
    def test_create_original_plan_completion_and_complete(self):
        with mock.patch.dict(os.environ,
                             {"NM_NOVEL_ARC_CHAPTERS": "2"}):
            created = self.engine.create_original(
                "The Cartographer of Ash. A mapmaker charts a city "
                "that rearranges itself every night, and the guild "
                "will kill to keep its streets secret.",
                genre="fantasy")
            slug = created["slug"]
            self.assertEqual(created["status"], "created")
            plan = self.engine.plan_completion(slug, arcs=2)
            self.assertEqual(len(plan["briefs"]), 4)
            self.assertIn("payoff_schedule",
                          plan["completion"])
            bible = self.engine.bibles.load(slug)
            self.assertTrue(any(r.text.startswith("PLANNED")
                                for r in bible.recaps))
            done = self.engine.complete(slug, words=300)
            self.assertEqual([c["number"] for c in done["chapters"]],
                             [1, 2, 3, 4])
            status = self.engine.status(slug)
            self.assertTrue(status["completion"]["progress"]["done"])
            again = self.engine.complete(slug, words=300)
            self.assertEqual(again["chapters"], [])

    def test_unending_tension_ledger_and_escalation(self):
        created = self.engine.create_original(
            "Starfall Keep. A garrison of exiles holds a mountain "
            "pass against an empire that has forgotten them.",
            genre="fantasy")
        slug = created["slug"]
        # seed a flatlined tension history: planner must escalate
        state = self.engine._load_state(slug)
        state["tension"]["history"] = [
            {"chapter": i, "tension": 0.1, "beat": "x",
             "escalated": False} for i in (1, 2, 3)]
        self.engine._save_state(slug, state)
        written = self.engine.write(slug, n=2, words=300,
                                    mode="unending")
        self.assertEqual(len(written["chapters"]), 2)
        self.assertTrue(written["chapters"][0]["escalated"])
        state = self.engine._load_state(slug)
        ledger = state["tension"]
        self.assertGreaterEqual(ledger["escalations"], 1)
        self.assertTrue(ledger["stakes"])
        self.assertGreaterEqual(len(ledger["history"]), 5)
        self.assertIn("tension", written["chapters"][0]["qa"]["scores"])


class TestHumanLikenessAndFeedback(_EngineCase):
    def test_humanize_floor_improves_tells_and_rhythm(self):
        bad = (
            "It is important to note that he walked to the gate. "
            "Furthermore, moreover, he walked to the gate in a sense "
            "of unease. Little did he know the tapestry would delve "
            "into a mix of emotions at the gate. He walked to the "
            "gate and he walked to the gate and he walked to the "
            "gate.\n\nIn the end, what mattered was the lesson he "
            "learned that sometimes love conquers all.")
        before = self.engine._human_likeness(bad)
        fixed = self.engine._humanize_floor(bad)
        after = self.engine._human_likeness(fixed)
        self.assertLess(before["score"], 0.8)
        self.assertGreater(after["score"], before["score"])
        self.assertNotIn("love conquers", fixed)

    def test_feedback_moves_preferences_and_next_plan_reflects(self):
        slug = self.add_main()
        result = self.engine.feedback(
            slug, 6, "complaint: too slow, more dialogue please",
            user="owner")
        prefs = result["preferences"]
        self.assertGreater(prefs["pacing"], 0.5)
        self.assertIsNotNone(prefs["dialogue_target"])
        plan = self.engine.plan_arc(slug, chapters=2)
        brief_prefs = plan["arc"]["briefs"][0]["reader_preferences"]
        self.assertEqual(brief_prefs["dialogue_target"],
                         prefs["dialogue_target"])
        captured = {}
        original_generate = self.engine._generate_chapter

        def capturing(*args, **kwargs):
            captured.update(kwargs)
            return original_generate(*args, **kwargs)

        self.engine._generate_chapter = capturing
        self.engine.write(slug, n=1, words=300)
        self.assertEqual(
            captured["preferences"]["dialogue_target"],
            prefs["dialogue_target"])

    def test_corrupt_state_quarantined_not_crash(self):
        slug = self.add_main()
        path = self.engine._state_path(slug)
        path.write_text("{not json", encoding="utf-8")
        status = self.engine.status(slug)
        self.assertEqual(status["slug"], slug)
        quarantined = list(path.parent.glob("novel_engine.json.corrupt-*"))
        self.assertTrue(quarantined)

    def test_set_direction_persists(self):
        slug = self.add_main()
        self.engine.set_direction(slug, "climax", user="owner")
        self.assertEqual(self.engine.status(slug)["direction"], "climax")
        plan = self.engine.plan_arc(slug, chapters=2)
        self.assertEqual(plan["direction"], "climax")


class TestSixModes(_EngineCase):
    def test_defaults_and_set_mode_persists(self):
        slug = self.add_main()
        self.assertEqual(self.engine.status(slug)["mode"],
                         "continue_ongoing")
        finished = self.engine.add(
            "https://fake/novel/finished-saga")["slug"]
        self.assertEqual(self.engine.status(finished)["mode"], "sequel")
        original = self.engine.create_original(
            "A lighthouse keeper tends a light that ships follow "
            "into the past.")["slug"]
        self.assertEqual(self.engine.status(original)["mode"],
                         "original_ending")
        self.engine.set_mode(slug, "continue_unending", user="owner")
        fresh = NovelEngine(self.ctx)
        self.assertEqual(fresh.status(slug)["mode"], "continue_unending")

    def test_each_mode_signature_behaviour(self):
        with mock.patch.dict(os.environ,
                             {"NM_NOVEL_ARC_CHAPTERS": "2"}):
            # continue_ongoing: anchors at author's latest
            slug = self.add_main()
            written = self.engine.write(slug, n=1, words=300,
                                        mode="continue_ongoing")
            self.assertEqual(written["chapters"][0]["number"], 7)
            self.assertEqual(written["novel_mode"], "continue_ongoing")
            # continue_unending: tension ledger, no ending brief
            self.engine.set_mode(slug, "continue_unending")
            plan = self.engine.plan_completion(slug)
            self.assertIsNone(plan["completion"])
            self.assertTrue(all(b["ending_aware"] is False
                                for b in plan["briefs"]))
            written = self.engine.write(slug, n=1, words=300,
                                        mode="continue_unending")
            self.assertEqual(len(written["chapters"]), 1)
            state = self.engine._load_state(slug)
            self.assertIn("tension", state)
            # extended_ending: more briefs before payoff than plain
            self.engine.set_mode(slug, "extended_ending")
            extended = self.engine.plan_completion(slug, arcs=2)
            self.engine.set_mode(slug, "sequel")
            plain = self.engine.plan_completion(slug, arcs=2)
            self.assertGreater(len(extended["briefs"]),
                               len(plain["briefs"]))
            self.assertTrue(extended["completion"]["extended"])
            # sequel anchors at completed source's final chapter
            finished = self.engine.add(
                "https://fake/novel/finished-saga")["slug"]
            written = self.engine.write(finished, n=1, words=300,
                                        mode="sequel")
            self.assertEqual(written["chapters"][0]["number"], 5)
            # original_ending outline terminates
            original = self.engine.create_original(
                "A clockmaker builds a clock that counts down to "
                "something nobody will name.")["slug"]
            plan = self.engine.plan_completion(original, arcs=1)
            self.assertTrue(plan["briefs"][-1]["ending_aware"])
            self.assertIn("Final chapter",
                          plan["briefs"][-1]["beat_note"])
            # original_unending: no ending, tension ledger governs
            self.engine.set_mode(original, "original_unending")
            plan = self.engine.plan_completion(original)
            self.assertIsNone(plan["completion"])
            written = self.engine.write(original, n=1, words=300,
                                        mode="original_unending")
            self.assertEqual(len(written["chapters"]), 1)
            with self.assertRaises(Exception):
                self.engine.complete(original, words=300)


if __name__ == "__main__":
    unittest.main()
