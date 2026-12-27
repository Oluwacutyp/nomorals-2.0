"""Plain-word paydown tranche 3 tests.

Next 65 tools stacked on tranche 2 (PR95), four utterances
each. Selection evidence and its static limits are recorded
in plain_word_examples; overlay membership earns no
independent census credit by itself.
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
)

TRANCHE3 = (
    "macro_show", "macro_delete", "whatsapp_group_leave",
    "whatsapp_group_rename", "whatsapp_channel_post",
    "whatsapp_community_create", "whatsapp_channel_create",
    "whatsapp_groups", "card_check", "studio_grade_curves",
    "memory_tune_weights", "whatsapp_group_create",
    "craftlauncher", "unzip_send", "library_progress",
    "whatsapp_group_invite", "library_tag", "scope_check",
    "social_send", "story_following", "telegram_delete",
    "lint", "index_repo", "telegram_forum_topic",
    "finance_trade", "model", "library_read", "branch_list",
    "library_declassify", "studio_rough_cut", "tempnumber",
    "story_prev", "service_call", "branch_write",
    "telegram_members", "telegram_pin", "apply_patch",
    "music", "story_next", "studio_render_timeline",
    "whatsapp_group_info", "whatsapp_group_describe",
    "a2a_cancel", "payload_keylogger", "video_animate",
    "camera_look", "tgbot_pin", "vision_describe",
    "installed_apps", "plan_add", "ban_set_state",
    "bisect_regression", "bible_show", "studio_split_scenes",
    "studio_fade", "bible_build_text", "macro_run",
    "error_budget_status", "research_remove_watch",
    "whatsapp_group_members", "macro_import", "git_stash",
    "visuals_action", "studio_timeline_new", "git_branch",
)


def spec(name, description="", examples=None):
    return {"name": name, "description": description,
            "examples": examples or [], "parameters": {},
            "action_capabilities": {},
            "capability": "agent.plan", "needs_brain": False,
            "metadata": {"graph": {}}}


RICH = [
    spec("macro_show",
         "Show the recorded steps and actions inside a macro"),
    spec("macro_delete",
         "Delete and erase a recorded macro permanently"),
    spec("telegram_pin",
         "Pin a message in the telegram group directly as "
         "the account owner"),
    spec("tgbot_pin",
         "Pin a message in a group through the telegram bot"),
]
TERSE = [spec("macro_show", "Show a macro."),
         spec("macro_delete", "Delete a macro.")]


class Tranche3ShapeTests(unittest.TestCase):
    def test_next_65_present_four_each(self):
        self.assertEqual(len(TRANCHE3), 65)
        self.assertEqual(len(set(TRANCHE3)), 65)
        self.assertEqual(len(PLAIN_WORD_EXAMPLES), 195)
        for name in TRANCHE3:
            examples = PLAIN_WORD_EXAMPLES[name]
            self.assertEqual(len(examples), 4, name)
            self.assertEqual(len(set(examples)), 4, name)

    def test_diversity_every_tranche3_tool(self):
        for name in TRANCHE3:
            diversity = paraphrase_diversity(
                PLAIN_WORD_EXAMPLES[name])
            self.assertGreaterEqual(
                diversity["distinct_forms"], 2, name)
            self.assertGreaterEqual(
                diversity["distinct_leading_verbs"], 3, name)
            self.assertEqual(diversity["flags"], [], name)
            self.assertLess(
                diversity["mean_pairwise_overlap"], 0.4, name)

    def test_mean_overlap_bounded(self):
        overlaps = [paraphrase_diversity(
            PLAIN_WORD_EXAMPLES[name])["mean_pairwise_overlap"]
            for name in TRANCHE3]
        self.assertLess(sum(overlaps) / len(overlaps), 0.25)


class Tranche3AuditTests(unittest.TestCase):
    def test_rich_description_utterances_scored(self):
        out = paraphrase_specs(RICH, only="macro_show")
        row = out["rows"][0]
        self.assertEqual(len(row["utterances"]), 4)
        self.assertTrue(row["in_overlay"])
        self.assertGreaterEqual(row["reachable_utterances"], 1)

    def test_overlay_alone_earns_no_credit(self):
        out = paraphrase_specs(TERSE, only="macro_show")
        self.assertEqual(
            out["rows"][0]["reachable_utterances"], 0)

    def test_rival_pair_distinguishable_in_compiler(self):
        plan = compile_intent(
            "pin that message through the telegram bot", RICH)
        step = plan["steps"][0]
        self.assertEqual(step["candidates"][0]["tool"],
                         "tgbot_pin")

    def test_missing_and_status_counts(self):
        out = paraphrase_specs(RICH)
        self.assertEqual(out["overlay_tools"], 195)
        self.assertEqual(len(out["missing_overlay_tools"]), 191)
        self.assertIn("git_branch",
                      out["missing_overlay_tools"])
        status = plain_word_census("status")
        self.assertEqual(status["overlay_tools"], 195)

    def test_receipt_deterministic(self):
        a = paraphrase_specs(RICH)["receipt_hash"]
        b = paraphrase_specs(list(reversed(RICH)))[
            "receipt_hash"]
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
