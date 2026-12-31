"""Creative studio arsenal skill: seed presence, routing, doctrine pins."""

from __future__ import annotations

import unittest
from pathlib import Path

from nomorals.skills.filebook import FileSkillLibrary, render_index, seed_library_dir

SKILL_ID = "creative-studio-arsenal"


class CreativeStudioArsenalSkillTests(unittest.TestCase):
    def setUp(self):
        self.lib = FileSkillLibrary(
            user_dir=Path("/nonexistent-user-root-for-tests"))
        self.seed = [d for d in self.lib.docs(include_drafts=False)
                     if d.origin == "seed"]
        self.doc = next((d for d in self.seed if d.id == SKILL_ID), None)

    def test_skill_is_seeded_once_with_routable_frontmatter(self):
        self.assertIsNotNone(self.doc, f"{SKILL_ID} missing from seed library")
        self.assertEqual([d.id for d in self.seed].count(SKILL_ID), 1)
        self.assertEqual(self.doc.layer, "media")
        self.assertTrue(self.doc.summary)
        self.assertTrue(self.doc.topics)
        self.assertTrue(self.doc.triggers)
        self.assertGreater(len(self.doc.body), 4000)

    def test_arsenal_doctrine_is_present(self):
        self.assertIsNotNone(self.doc)
        body = self.doc.body.lower()
        for needle in (
            "hyperframes", "scroll-world", "walk-in", "motionsites",
            "teardown", "papercraft", "claymation", "stickman",
            "lemo-animi", "factory-skill", "abyssal-garden",
            "tailfin", "claude-of-tanks", "comfyui", "hy-world",
            "mcp-for-blender", "manim", "gsap", "three.js",
            "registry is not wiring", "no bulk install",
            "profile gate", "remotion licence", "canary", "peace",
            "arena", "frame check", "loudness", "paid compute",
            "mediabunny", "satori",
        ):
            self.assertIn(needle, body, needle)

    def test_routing_reaches_creative_studio_arsenal(self):
        for query in (
            "creative studio hyperframes scroll-world cinematic landing",
            "papercraft claymation stickman video comfyui blender",
        ):
            routed = self.lib.route(query, limit=3)
            self.assertIn(SKILL_ID, [d.id for d, _ in routed], query)

    def test_index_lists_the_skill_and_matches_render(self):
        checked_in = (seed_library_dir() / "INDEX.md").read_text(
            encoding="utf-8")
        self.assertIn(f"`{SKILL_ID}`", checked_in)
        self.assertEqual(checked_in, render_index(self.seed))


if __name__ == "__main__":
    unittest.main()
