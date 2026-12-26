"""Plain-word paraphrase diversity tranche 2 tests.

Four utterances per overlay tool (imperative, question/
indirect, synonym-led). Diversity is measured (form mix,
leading verbs, pairwise overlap) and every utterance is
scored with the examples field excluded and name tokens
stripped, so overlay membership earns no independent
credit by itself.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nomorals.tools.plain_word import compile_intent  # noqa: E402
from nomorals.tools.plain_word_census import (  # noqa: E402
    paraphrase_specs,
    plain_word_census,
)
from nomorals.tools.plain_word_examples import (  # noqa: E402
    PLAIN_WORD_EXAMPLES,
    paraphrase_diversity,
    utterance_form,
)


def spec(name, description="", examples=None):
    return {"name": name, "description": description,
            "examples": examples or [], "parameters": {},
            "action_capabilities": {},
            "capability": "agent.plan", "needs_brain": False,
            "metadata": {"graph": {}}}


RICH = [
    spec("telegram_unban",
         "Remove the ban restriction from a group user so "
         "they can rejoin the telegram chat"),
    spec("telegram_promote",
         "Make a group member an admin with administrator "
         "powers in telegram"),
]
TERSE = [spec("telegram_unban", "Unban a user."),
         spec("telegram_promote", "Promote a user to admin.")]


class TrancheShapeTests(unittest.TestCase):
    def test_four_utterances_each(self):
        self.assertEqual(len(PLAIN_WORD_EXAMPLES), 195)
        for name, examples in PLAIN_WORD_EXAMPLES.items():
            self.assertEqual(len(examples), 4, name)
            self.assertEqual(len(set(examples)), 4, name)

    def test_every_tool_has_form_and_verb_variety(self):
        for name, examples in PLAIN_WORD_EXAMPLES.items():
            diversity = paraphrase_diversity(examples)
            self.assertGreaterEqual(
                diversity["distinct_forms"], 2, name)
            self.assertGreaterEqual(
                diversity["distinct_leading_verbs"], 3, name)
            self.assertEqual(diversity["flags"], [], name)

    def test_mean_overlap_bounded(self):
        overlaps = [paraphrase_diversity(ex)[
            "mean_pairwise_overlap"]
            for ex in PLAIN_WORD_EXAMPLES.values()]
        self.assertLess(max(overlaps), 0.4)
        self.assertLess(sum(overlaps) / len(overlaps), 0.25)


class DiversityFunctionTests(unittest.TestCase):
    def test_forms(self):
        self.assertEqual(utterance_form("can you ban them"),
                         "question")
        self.assertEqual(utterance_form("how do i join"),
                         "question")
        self.assertEqual(utterance_form("i need a number"),
                         "indirect")
        self.assertEqual(utterance_form("ban that member"),
                         "imperative")
        self.assertEqual(utterance_form(""), "empty")

    def test_near_duplicates_flagged(self):
        diversity = paraphrase_diversity([
            "ban that user from the telegram group",
            "ban that user from the telegram group please"])
        self.assertIn("near_duplicate_pair",
                      diversity["flags"])
        self.assertIn("single_form", diversity["flags"])

    def test_malformed_input_named_empty(self):
        diversity = paraphrase_diversity("not a list")
        self.assertEqual(diversity["utterances"], 0)
        self.assertIsNone(diversity["mean_pairwise_overlap"])


class ParaphraseAuditTests(unittest.TestCase):
    def test_rich_description_utterances_scored(self):
        out = paraphrase_specs(RICH, only="telegram_unban")
        row = out["rows"][0]
        self.assertEqual(len(row["utterances"]), 4)
        self.assertTrue(row["in_overlay"])
        self.assertGreaterEqual(row["reachable_utterances"], 1)
        forms = {u["form"] for u in row["utterances"]}
        self.assertIn("question", forms)

    def test_overlay_alone_earns_no_credit(self):
        out = paraphrase_specs(TERSE, only="telegram_unban")
        row = out["rows"][0]
        self.assertEqual(row["reachable_utterances"], 0)

    def test_missing_overlay_tools_named(self):
        out = paraphrase_specs(RICH)
        self.assertEqual(out["audited_tools"], 2)
        self.assertEqual(len(out["missing_overlay_tools"]), 193)
        self.assertIn("git_commit",
                      out["missing_overlay_tools"])

    def test_receipt_deterministic(self):
        a = paraphrase_specs(RICH)["receipt_hash"]
        b = paraphrase_specs(list(reversed(RICH)))[
            "receipt_hash"]
        self.assertEqual(a, b)

    def test_action_and_refusals(self):
        out = plain_word_census("paraphrase", specs=RICH)
        self.assertTrue(out["ok"], out)
        self.assertFalse(out["executed"])
        self.assertEqual(out["overlay_tools"], 195)
        self.assertFalse(plain_word_census(
            "paraphrase", tool="no_such_tool",
            specs=RICH)["ok"])
        self.assertFalse(plain_word_census(
            "paraphrase", limit=0, specs=RICH)["ok"])
        status = plain_word_census("status")
        self.assertEqual(status["overlay_tools"], 195)

    def test_compiler_uses_paraphrase(self):
        plan = compile_intent(
            "can you let that banned member back into "
            "the group", TERSE)
        step = plan["steps"][0]
        self.assertEqual(step["candidates"][0]["tool"],
                         "telegram_unban")


if __name__ == "__main__":
    unittest.main()
