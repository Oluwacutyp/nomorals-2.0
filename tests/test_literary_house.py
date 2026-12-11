"""Literary House: persistent literary personas, standalone + orchestrated.

Heuristic floors only — no model answers in these tests (context has no
router, so ``model_available`` is False and every floor is exercised).
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from unittest import mock
from types import SimpleNamespace

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from nomorals.books.literary_house import ROLES, LiteraryHouse

EXPECTED_ROLES = {
    "novelist", "poet", "short_story_writer", "playwright", "screenwriter",
    "essayist", "biographer", "translator", "developmental_editor",
    "line_editor", "copy_editor", "critic", "beta_reader", "publisher",
    "agent", "archivist", "librarian", "storyteller"}

ROTTEN_BUT_STRUCTURED = "\n\n".join([
    "She felt very tired and she saw that the very old gate seemed really "
    "heavy. " * 6 + '"Open it," Mara said. "Now."',
    "He felt very afraid and he noticed that the very dark hall seemed "
    "really long. " * 6 + '"I cannot," Jonah whispered. "You know why."',
    "She felt very angry and she watched that the very cold wind seemed "
    "really sharp. " * 6 + 'Mara turned at the gate. "Then who locked it?"'])


class _FakeEngine:
    def __init__(self):
        self.calls = []

    def search(self, query):
        self.calls.append(("search", query))
        return {"candidates": [
            {"title": "Cultivation Online", "author": "MyLittleBrother",
             "chapters": 2400},
            {"title": "Cultivation Online (stub)", "author": "copy",
             "chapters": 12}],
            "ambiguous": True}

    def status(self, slug):
        self.calls.append(("status", slug))
        return {"slug": slug, "official_latest": 2400,
                "continuation_latest": 2403, "state": "following"}

    def write(self, slug, n=1, direction="faithful"):
        self.calls.append(("write", slug, n, direction))
        return {"ok": True, "text": "Chapter 2401. The gate opened.",
                "summary": "wrote 1 chapter"}


class LiteraryHouseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.ctx = SimpleNamespace(
            settings=SimpleNamespace(workspace_dir=self.tmp))
        self.house = LiteraryHouse(self.ctx)

    def reload(self, engine=None):
        return LiteraryHouse(self.ctx, engine=engine)

    # ── roster / persistence ─────────────────────────────────────────────
    def test_seed_roster_all_roles_named_personas(self):
        self.assertEqual(set(ROLES), EXPECTED_ROLES)
        roster = self.house.roster()
        self.assertEqual(len(roster), 18)
        for entry in roster:
            self.assertGreaterEqual(entry["persona_count"], 1, entry)
            self.assertTrue(entry["responsibilities"])
            self.assertTrue(entry["style_traits"])
            self.assertTrue(entry["qa_duties"])
            self.assertTrue(entry["description"])
        names = [p.name for p in self.house.list_personas()]
        self.assertEqual(len(names), len(set(names)))  # distinct people
        voices = [p.voice for p in self.house.list_personas()]
        self.assertEqual(len(voices), len(set(voices)))  # distinct voices
        path = os.path.join(self.tmp, "books", "literary_house",
                            "personas.json")
        self.assertTrue(os.path.exists(path))

    def test_persistence_reload_and_memory_survives(self):
        poet = self.house.list_personas("poet")[0]
        self.house.remember(poet, "the sea poems are the ones that last")
        self.house.work(poet, "the night sea")
        again = self.reload()
        poet2 = again.persona(poet.id)
        self.assertIsNotNone(poet2)
        self.assertEqual(poet2.name, poet.name)
        notes = [n["note"] for n in poet2.memory_notes]
        self.assertIn("the sea poems are the ones that last", notes)
        self.assertTrue(any("poem" in n for n in notes))
        # lookup by name too
        self.assertEqual(again.persona(poet.name).id, poet.id)

    def test_corrupt_store_quarantined_and_reseeded(self):
        path = self.house.personas_path
        path.write_text("{not json", encoding="utf-8")
        again = self.reload()
        self.assertEqual(len(again.list_personas()), 18)
        quarantined = [f for f in os.listdir(path.parent)
                       if "corrupt" in f]
        self.assertTrue(quarantined)

    def test_create_persona(self):
        p = self.house.create_persona("poet", name="Test Poet",
                                      voice="ash and honey",
                                      genre="elegy")
        self.assertEqual(p.role, "poet")
        self.assertEqual(self.house.persona("Test Poet").id, p.id)
        self.assertEqual(len(self.house.list_personas("poet")), 2)
        auto = self.house.create_persona("critic")  # auto-named
        self.assertTrue(auto.name)
        with self.assertRaises(ValueError):
            self.house.create_persona("astronaut")
        # survives reload
        self.assertIsNotNone(self.reload().persona(p.id))

    # ── standalone floors ────────────────────────────────────────────────
    def test_poet_floor_forms(self):
        free = self.house.work("poet", "the sea at dawn")
        self.assertEqual(free["kind"], "poem")
        self.assertEqual(free["source"], "heuristic")
        self.assertIn("sea", free["text"].lower())
        self.assertTrue(free["imagery"])
        self.assertEqual(len(free["syllables_per_line"]),
                         len([ln for ln in free["text"].splitlines()
                              if ln.strip()]))
        sonnet = self.house.work("poet", "lost love", form="sonnet")
        self.assertEqual(len([ln for ln in sonnet["text"].splitlines()
                              if ln.strip()]), 14)
        haiku = self.house.work("poet", "first snow", form="haiku")
        self.assertEqual(len(haiku["text"].strip().splitlines()), 3)

    def test_critic_floor_scored_specific(self):
        r = self.house.work("critic", "review this",
                            text=ROTTEN_BUT_STRUCTURED)
        self.assertEqual(r["kind"], "review")
        self.assertIsInstance(r["score"], int)
        self.assertLess(r["score"], 60)
        self.assertIn(r["verdict"], ("ship", "revise", "rewrite"))
        self.assertTrue(r["issues"])
        self.assertTrue(r["quoted"])  # evidence quoted
        self.assertIn(str(r["score"]), r["text"])

    def test_beta_reader_floor(self):
        r = self.house.work("beta_reader", "read this",
                            text=ROTTEN_BUT_STRUCTURED)
        self.assertEqual(r["kind"], "reader_reaction")
        self.assertIn("would_continue", r)
        self.assertTrue(r["lean_in_paragraphs"])  # dialogue paragraphs

    def test_editors_floors_concrete(self):
        dev = self.house.work("developmental_editor", "edit",
                              text=ROTTEN_BUT_STRUCTURED)
        self.assertEqual(dev["kind"], "developmental_pass")
        self.assertTrue(dev["edits"])
        self.assertTrue(all(e.get("fix") for e in dev["edits"]))
        line = self.house.work("line_editor", "edit",
                               text=ROTTEN_BUT_STRUCTURED)
        self.assertTrue(line["edits"])
        self.assertTrue(all(e["before"] and e["after"]
                            for e in line["edits"]))
        copy = self.house.work(
            "copy_editor", "edit",
            text="hello  world .  this is  the the end")
        self.assertEqual(copy["edited_text"],
                         "Hello world. This is the end.")
        self.assertTrue(copy["changes"])

    def test_translator_honest_floor_never_fake(self):
        r = self.house.work(
            "translator", "translate this",
            text="Maria paid 42 coins for the harbour house. "
                 "It was a piece of cake, she said. "
                 "The harbour house kept its secrets.",
            language="French")
        self.assertFalse(r["translated"])  # no model -> no fake translation
        self.assertEqual(r["language"], "French")
        self.assertEqual(len(r["segments"]), 3)
        self.assertIn("Maria", r["preserve"]["names"])
        self.assertIn("42", r["preserve"]["numbers"])
        self.assertIn("piece of cake", r["idioms"])
        self.assertTrue(any(g["term"] == "harbour" for g in r["glossary"]))
        self.assertIn("will not fake", r["text"])

    def test_form_writers_floors(self):
        cases = {
            "short_story_writer": ("a kept promise", "short_story"),
            "playwright": ("the last conversation", "play_scene"),
            "screenwriter": ("leaving the island", "screenplay_scene"),
            "essayist": ("attention", "essay"),
            "biographer": ("Ada Lovelace", "biography"),
            "storyteller": ("the keeper and the storm", "tale"),
        }
        for role, (task, kind) in cases.items():
            r = self.house.work(role, task)
            self.assertEqual(r["kind"], kind, role)
            self.assertGreater(len(r["text"]), 200, role)
            self.assertEqual(r["role"], role)
        play = self.house.work("playwright", "the last conversation")
        self.assertIn("MARA:", play["text"])
        screen = self.house.work("screenwriter", "leaving")
        self.assertIn("INT.", screen["text"])
        bio = self.house.work("biographer", "Ada Lovelace")
        self.assertTrue(bio["research_gaps"])  # gaps named, not invented

    def test_publisher_and_agent_floors(self):
        pub = self.house.work("publisher", "release the lighthouse novel",
                              genre="gothic")
        self.assertEqual(pub["kind"], "release_plan")
        self.assertTrue(pub["plan"] and pub["cadence"] and pub["risks"])
        agent = self.house.work(
            "agent", "An exiled heir must betray the sister who hid her "
                     "secret power to reclaim a forbidden throne, or watch "
                     "the last of her house die in exile.",
            genre="fantasy")
        self.assertEqual(agent["kind"], "acquisition_verdict")
        self.assertIn(agent["verdict"],
                      ("sign", "revise-and-resubmit", "pass"))
        self.assertTrue(agent["reasons"])

    # ── delegation to NovelEngine (duck-typed, injected) ─────────────────
    def test_archivist_librarian_delegation_fake_engine(self):
        engine = _FakeEngine()
        house = self.reload(engine=engine)
        lib = house.work("librarian", "Cultivation Online")
        self.assertTrue(lib["ok"])
        self.assertEqual(lib["source"], "engine")
        self.assertEqual(len(lib["recommendations"]), 2)
        self.assertIn("Cultivation Online", lib["text"])
        self.assertIn("never choose blindly", lib["text"])  # ambiguous
        arch = house.work("archivist", "status", slug="cultivation-online")
        self.assertTrue(arch["ok"])
        self.assertEqual(arch["data"]["official_latest"], 2400)
        self.assertIn(("status", "cultivation-online"), engine.calls)

    def test_novelist_commission_records_and_delegates(self):
        engine = _FakeEngine()
        house = self.reload(engine=engine)
        novelist = house.list_personas("novelist")[0]
        before = len(novelist.bibliography)
        r = house.work(novelist, "continue it", slug="cultivation-online",
                       title="Cultivation Online — continuation")
        self.assertEqual(r["source"], "engine")
        self.assertIn(("write", "cultivation-online", 1, "faithful"),
                      engine.calls)
        self.assertEqual(len(novelist.bibliography), before + 1)
        # standalone commission without a slug writes an opening
        r2 = house.work(novelist, "a lighthouse keeper hides a letter",
                        title="The Keeper's Letter")
        self.assertIn("Chapter One", r2["text"])
        self.assertEqual(len(novelist.bibliography), before + 2)

    # ── growth ───────────────────────────────────────────────────────────
    def test_bibliography_growth_and_drift(self):
        poet = self.house.list_personas("poet")[0]
        self.house.record_work(poet, {
            "title": "First Sea", "kind": "poem",
            "text": "The sea at dawn, the tide at noon, salt on the sill "
                    "and gulls over the harbour water."})
        self.house.record_work(poet, {
            "title": "City Static", "kind": "poem",
            "text": "Neon arithmetic, subway thunder, algorithms of "
                    "concrete and electric hunger downtown."})
        self.assertEqual(len(poet.bibliography), 2)
        self.assertIn("style_drift", poet.bibliography[1])
        self.assertTrue(any("drift" in g["note"] for g in poet.growth_log))
        again = self.reload().persona(poet.id)
        self.assertEqual([w["title"] for w in again.bibliography],
                         ["First Sea", "City Static"])

    # ── collaboration ────────────────────────────────────────────────────
    def test_collaboration_transcript_attribution_and_dissent(self):
        # structurally sound, prose rotten: editor ships, critic dissents
        t = self.house.collaborate(
            ["developmental_editor", "critic"], "judge this chapter",
            text=ROTTEN_BUT_STRUCTURED)
        self.assertEqual(len(t["steps"]), 2)
        self.assertTrue(all(s["persona"] and s["role"] for s in t["steps"]))
        self.assertEqual(t["steps"][0]["verdict"], "ship")
        self.assertNotEqual(t["steps"][1]["verdict"], "ship")
        self.assertTrue(t["steps"][1]["dissent"])
        self.assertTrue(t["dissents"])
        # transcript persisted + relationships recorded
        saved = self.reload().collaborations()
        self.assertEqual(saved[-1]["id"], t["id"])
        critic = self.reload().list_personas("critic")[0]
        self.assertTrue(any(r["role"] == "developmental_editor"
                            for r in critic.relationships))

    def test_convene_production_team_rounds(self):
        t = self.house.convene(
            "a lighthouse keeper hides a letter",
            roles=["novelist", "developmental_editor", "novelist",
                   "line_editor", "critic"])
        actions = [s["action"] for s in t["steps"]]
        self.assertEqual(actions, ["chapter", "developmental_pass",
                                   "revise", "line_pass", "review"])
        self.assertTrue(t["final_text"])
        # revised text differs from the draft (revision actually happened)
        self.assertNotEqual(t["steps"][2]["text"], t["steps"][0]["text"])
        cast_names = [c["persona"] for c in t["cast"]]
        self.assertEqual(cast_names[0], cast_names[2])  # same novelist

    def test_work_unknown_persona_raises(self):
        with self.assertRaises(ValueError):
            self.house.work("Nobody Here", "write something")


class _FakeProvisioner:
    def __init__(self):
        self.assigned, self.verified = [], []

    def available(self):
        return [{"name": "tiny-1b", "tier": "small", "quality": 0.2,
                 "tags": ["fast", "cheap"]},
                {"name": "mid-8b", "tier": "standard", "quality": 0.55},
                {"name": "big-70b", "tier": "strong", "quality": 0.9}]

    def assign(self, role, tier):
        self.assigned.append((role, tier))
        return {"small": "tiny-1b", "standard": "mid-8b",
                "strong": "big-70b"}[tier]

    def verify(self, model):
        self.verified.append(model)
        return model != "broken"


class TeamAndProofTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.ctx = SimpleNamespace(
            settings=SimpleNamespace(workspace_dir=self.tmp))
        self.house = LiteraryHouse(self.ctx)

    # ── model routing + provisioning ─────────────────────────────────────
    def test_role_tier_defaults_and_overrides(self):
        self.assertEqual(self.house.resolve_model("copy_editor")["tier"],
                         "small")
        self.assertEqual(self.house.resolve_model("beta_reader")["tier"],
                         "small")
        self.assertEqual(self.house.resolve_model("novelist")["tier"],
                         "strong")
        self.assertEqual(
            self.house.resolve_model("developmental_editor")["tier"],
            "strong")
        # persona override
        self.house.set_model_tier("copy_editor", "strong")
        route = self.house.resolve_model("copy_editor")
        self.assertEqual((route["tier"], route["source"]),
                         ("strong", "persona"))
        # env override: tier name and concrete model name
        with mock.patch.dict(
                os.environ, {"NM_LITERARY_MODEL_POET": "small",
                             "NM_LITERARY_MODEL_CRITIC": "my-model-x"}):
            self.assertEqual(self.house.resolve_model("poet")["tier"],
                             "small")
            critic = self.house.resolve_model("critic")
            self.assertEqual(critic["model"], "my-model-x")
            self.assertEqual(critic["source"], "env")

    def test_provision_fake_provisioner(self):
        prov = _FakeProvisioner()
        report = self.house.provision(prov)
        self.assertEqual(report["summary"]["personas"], 18)
        self.assertEqual(report["summary"]["ok"], 18)
        by_role = {r["role"]: r for r in report["roles"]}
        self.assertEqual(by_role["novelist"]["model"], "big-70b")
        self.assertEqual(by_role["copy_editor"]["model"], "tiny-1b")
        self.assertEqual(by_role["line_editor"]["model"], "mid-8b")
        self.assertTrue(all(r["detail"] for r in report["roles"]))
        # assignments persist across reload
        again = LiteraryHouse(self.ctx)
        self.assertEqual(again.list_personas("novelist")[0].model,
                         "big-70b")
        self.assertEqual(again.list_personas("novelist")[0].model_tier,
                         "strong")

    def test_provision_no_provisioner_honest(self):
        report = self.house.provision()
        self.assertEqual(report["summary"]["personas"], 18)
        # no model answering in tests -> honestly not ok, floors carry
        self.assertEqual(report["summary"]["ok"], 0)
        self.assertIn("heuristic floor", report["roles"][0]["detail"])

    def test_provision_available_only_picks_by_tier(self):
        class AvailOnly:
            def available(self):
                return _FakeProvisioner().available()

            def verify(self, model):
                return True
        report = self.house.provision(AvailOnly())
        by_role = {r["role"]: r for r in report["roles"]}
        self.assertEqual(by_role["archivist"]["model"], "tiny-1b")
        self.assertEqual(by_role["translator"]["model"], "big-70b")
        self.assertEqual(report["summary"]["ok"], 18)

    # ── beta panel / reader simulation ───────────────────────────────────
    def test_beta_panel_parallel_consensus_dropoff(self):
        text = "\n\n".join([
            '"Run," Mara said. "The gate is closing and the secret dies '
            'with us if we stay."',
            " ".join(["The history of the harbour stretched back through "
                      "generations of careful record keeping and quiet "
                      "administration of the tides."] * 6),
            '"Then we jump," Jonah said. "Together?"'])
        panel = self.house.beta_panel(text, n=12, genre="fantasy")
        self.assertEqual(panel["readers"], 12)  # no cap, repeats numbered
        self.assertIn("mean_score", panel["consensus"])
        self.assertIn("stdev", panel["divergence"])
        self.assertEqual(len(panel["dropoff_curve"]), 3)
        # the exposition paragraph is the predicted drop point
        self.assertEqual(panel["predicted_drop_point"]["paragraph"], 2)
        self.assertLess(panel["predicted_completion"], 1.0)
        sim = self.house.simulate_readers(text, n=3)
        self.assertEqual(sim["readers"], 3)

    # ── continuity + stylometry ──────────────────────────────────────────
    def test_continuity_checker_catches_contradictions(self):
        text = ("Mara died at dawn. The bells rang twice over the harbour. "
                "Later, Mara smiled and said the tide would turn. "
                "Jonah, 17 years old, watched her. Jonah was 19 years old "
                "that winter. Mara's blue eyes narrowed. "
                "Mara's green eyes flashed.")
        out = self.house.continuity_check(text)
        kinds = {v["kind"] for v in out["violations"]}
        self.assertIn("dead_then_active", kinds)
        self.assertIn("age_changed", kinds)
        self.assertIn("eyes_changed", kinds)
        clean = self.house.continuity_check(
            "Mara opened the gate. Jonah followed her through.")
        self.assertTrue(clean["clean"])
        # archivist role pass
        via_role = self.house.work("archivist", "check", text=text)
        self.assertEqual(via_role["kind"], "continuity_check")
        self.assertGreater(via_role["count"], 0)

    def test_stylometry_in_critic_and_editor_passes(self):
        text = ROTTEN_BUT_STRUCTURED
        for role in ("critic", "line_editor", "developmental_editor",
                     "beta_reader"):
            r = self.house.work(role, "x", text=text)
            self.assertIn("stylometry", r, role)
            self.assertGreater(r["stylometry"]["words"], 100)
            self.assertIn("function_word_profile", r["stylometry"])

    # ── queue / growth / debate ──────────────────────────────────────────
    def test_queue_work_run_queue_priority_and_schedule(self):
        self.house.queue_work("poet", "the harbour at night", priority=1)
        self.house.queue_work("critic", "judge", priority=9,
                              text=ROTTEN_BUT_STRUCTURED)
        self.house.queue_work("poet", "future poem",
                              run_at="2999-01-01T00:00:00+00:00")
        self.assertEqual(len(self.house.list_queue("queued")), 3)
        ran = self.house.run_queue()
        self.assertEqual(len(ran), 2)  # future job not due
        self.assertEqual(ran[0]["role"], "critic")  # priority first
        self.assertTrue(all(j["status"] == "done" for j in ran))
        # queue survives reload
        again = LiteraryHouse(self.ctx)
        self.assertEqual(len(again.list_queue("queued")), 1)
        self.assertEqual(len(again.run_queue(force=True)), 1)

    def test_growth_arc(self):
        poet = self.house.list_personas("poet")[0]
        for title, text in [("One", "sea tide salt gull harbour dawn"),
                            ("Two", "neon subway concrete electric hunger")]:
            self.house.record_work(poet, {"title": title, "kind": "poem",
                                          "text": text * 4})
        arc = self.house.growth_arc(poet)
        self.assertEqual(arc["works"], 2)
        self.assertEqual(arc["phase"], "apprentice")
        self.assertTrue(arc["drift_series"])
        self.assertIn("summary", arc)

    def test_debate_adjudicated_dissent_preserved(self):
        d = self.house.debate("judge this chapter",
                              text=ROTTEN_BUT_STRUCTURED)
        self.assertEqual(len(d["positions"]), 3)
        self.assertTrue(d["rebuttals"])
        self.assertIn(d["ruling"], ("ship", "revise", "rewrite"))
        self.assertTrue(d["adjudicator"])
        saved = LiteraryHouse(self.ctx).collaborations()
        self.assertEqual(saved[-1]["id"], d["id"])

    # ── proof loop ───────────────────────────────────────────────────────
    def test_evaluate_detects_seeded_tells_and_repetition(self):
        bad = ("In today's vibrant tapestry, we delve into the intricate "
               "realm. Furthermore, it's important to note this testament "
               "to synergy. " * 4)
        scores = self.house.evaluate_chapter(bad)
        self.assertGreater(scores["ai_tells"], 0)
        self.assertGreater(scores["repetition"], 0.1)
        self.assertLess(scores["human_likeness"], 0.8)
        good = ('"You came back," Mara said. The gate stood open, the '
                'letter heavy in her sleeve. "I never left," Jonah said. '
                '"That was the secret. That was always the secret." '
                'She laughed then, surprised and furious and glad.')
        good_scores = self.house.evaluate_chapter(good, profile=good)
        self.assertGreater(good_scores["human_likeness"],
                           scores["human_likeness"])
        self.assertIsNotNone(good_scores["fingerprint_distance"])
        self.assertIn("tension", good_scores)

    def test_store_scores_history_trend(self):
        bad = self.house.evaluate_chapter("delve tapestry vibrant " * 10)
        good = self.house.evaluate_chapter(
            '"Run," she said. The secret gate, the blood price, the last '
            'chance — Mara ran, and Jonah ran with her into the dark.')
        self.house.store_scores("my-novel", 1, bad)
        self.house.store_scores("my-novel", 1, good)
        hist = LiteraryHouse(self.ctx).score_history("my-novel")
        self.assertEqual(hist["count"], 2)
        self.assertIn("human_likeness", hist["trend"])
        self.assertTrue(hist["improving"])

    def test_iterate_until_pass(self):
        drafts = ["delve into the vibrant tapestry furthermore " * 6,
                  '"The secret dies tonight," Mara said. Blood on the '
                  'gate, danger in the dark — she ran anyway, and the '
                  'last bell rang behind her like a threat.']
        result = self.house.iterate_until_pass(
            lambda rnd, fb: drafts[min(rnd - 1, 1)],
            gates={"human_likeness": 0.6, "repetition": 0.2},
            max_rounds=3)
        self.assertTrue(result["passed"])
        self.assertEqual(result["rounds"], 2)
        self.assertTrue(result["history"][0]["failures"])
        impossible = self.house.iterate_until_pass(
            lambda rnd, fb: drafts[0], gates={"human_likeness": 0.99},
            max_rounds=2)
        self.assertFalse(impossible["passed"])
        self.assertEqual(impossible["rounds"], 2)

    def test_collaborate_with_proof_gates(self):
        t = self.house.collaborate(
            ["novelist", "critic"], "a keeper hides a letter",
            gates={"human_likeness": 0.5, "continuity_violations": 0})
        self.assertEqual(t["steps"][-1]["action"], "iterate_until_pass")
        self.assertIn("scores", t["steps"][-1])


if __name__ == "__main__":
    unittest.main()
