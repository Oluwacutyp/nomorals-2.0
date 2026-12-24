"""Wave 50 suite — the three named owed failures, pinned at the root.

1. gapfix_calib_loop uncertainty: the pin assumed the raw
   ``failure + gap`` formula; the shipped ranking is evidence-shrunk
   (Wilson lower bound + ``n/(n+10)`` gap). Pin the shrinkage law
   itself: a thin all-fail slice must not outrank a proven-bad one.
2. voice_godtier fish freeform ``[curious]``: ``"Wait... what?"`` is
   one grammatical sentence but two performable beats; the question
   beat's direction tag was swallowed by the command opener. Pin
   beat splitting (and its non-splitting continuation side) plus
   terminal-``?`` precedence over a command opener.
3. personal_bot doc drift: the arena help line in
   ``docs/PERSONAL_BOT_COMMANDS.md`` is regenerated from the
   generator (pinned whole by ``test_doc_matches_generator``); pin
   here that the generated arena description is the three-arena
   text, so a stale doc cannot silently pass by both sides
   reverting.
"""

from __future__ import annotations

import unittest


class UncertaintyShrinkageTests(unittest.TestCase):
    def test_thin_all_fail_does_not_outrank_proven_bad(self) -> None:
        from nomorals.autonomy.model_weakness import learning_targets
        from nomorals.cognition.calibration import CalibrationStore

        store = CalibrationStore()
        for _ in range(3):  # thin: confident + always wrong, n=3
            store.record("thin", "m1", 0.9, False)
        for i in range(100):  # proven: 60/100 wrong at 0.9 stated
            store.record("proven", "m1", 0.9, i >= 60)
        targets = learning_targets(store)
        self.assertEqual(targets[0]["task"], "proven")
        self.assertGreater(targets[0]["uncertainty"],
                           targets[1]["uncertainty"])
        # The proven slice clears the collect-data bar; the thin
        # one, despite failing every time, does not yet.
        self.assertGreaterEqual(targets[0]["uncertainty"], 0.8)
        self.assertLess(targets[1]["uncertainty"], 0.8)


class PerformableBeatTests(unittest.TestCase):
    def test_ellipsis_question_is_two_beats_both_tags_survive(self) -> None:
        from nomorals.voice.director import PerformanceTuner, direct, render_fish

        tuner = PerformanceTuner(seed=3, intensity=4)
        self.assertEqual(tuner.segment("Wait... what?"),
                         ["Wait...", "what?"])
        out = render_fish(direct("Wait... what? [pause:800] Really!",
                                 seed=3, intensity=4))
        self.assertIn("[confident]", out)
        self.assertIn("[curious]", out)
        self.assertIn("[long pause]", out)

    def test_plain_ellipsis_continuation_stays_one_beat(self) -> None:
        from nomorals.voice.director import PerformanceTuner

        tuner = PerformanceTuner(seed=3, intensity=4)
        self.assertEqual(
            tuner.segment("He trailed off... and then left."),
            ["He trailed off... and then left."])
        self.assertEqual(tuner.segment("I thought... maybe."),
                         ["I thought... maybe."])

    def test_terminal_question_beats_command_opener(self) -> None:
        from nomorals.voice.director import detect_intent

        self.assertEqual(detect_intent("Wait, what?").kind, "question")
        self.assertEqual(
            detect_intent("Tell me, are you ready?").kind, "question")
        # The command side is unchanged without the terminal "?".
        self.assertEqual(detect_intent("Wait here").kind, "command")
        self.assertEqual(detect_intent("do it now please").kind, "command")


class ArenaDocLineTests(unittest.TestCase):
    def test_generated_arena_line_is_three_arenas(self) -> None:
        from nomorals.social.chat.personal_commands import (
            personal_botfather_commands,
        )

        entries = dict(personal_botfather_commands())
        self.assertIn("arena", entries)
        self.assertTrue(
            entries["arena"].startswith("three arenas, one verb namespace"),
            entries["arena"])


if __name__ == "__main__":
    unittest.main()
