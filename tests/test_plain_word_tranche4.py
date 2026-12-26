"""Plain-word paydown tranche 4 tests.

Next 65 tools stacked on tranche 3 (PR125), four utterances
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

TRANCHE4 = (
    "resend_report", "games", "llm_budget",
    "book_list", "whatsapp_group_settings", "media_job_status",
    "fs_copy", "write_rewrite", "document_pdf",
    "social_history", "mcp_resources", "tgbot_promote",
    "shorts_publish", "onion_fetch", "mcp_prompts",
    "osint_graph", "tgbot_admins", "corpus",
    "failure_digest", "graph_query", "library_sources",
    "research_cancel", "service_status", "reader_highlight",
    "zip_create", "photo_library", "finance_import",
    "media_hub", "image_inpaint", "memory_unified_recall",
    "report_publish", "verify_list", "llm_switch",
    "git_diff", "general_agent", "gen_shot_to_timeline",
    "fs_move", "web_fetch", "blender_live",
    "shuffle", "reader_stats", "fs_delete",
    "story_bookmark", "story_progress", "finance_log",
    "workspace_control", "presence_surfaces", "studio_automation_batch",
    "gen_shot", "zip_send", "library_session",
    "social_send_file", "side_chat", "briefing",
    "backup_now", "probe_overlimit", "git_status",
    "lip_sync", "builders_proxy_probe", "disclose_contacts",
    "profile", "document_text", "builders_proxy_health",
    "file_kind", "shell_run",
)


def spec(name, description="", examples=None):
    return {"name": name, "description": description,
            "examples": examples or [], "parameters": {},
            "action_capabilities": {},
            "capability": "agent.plan", "needs_brain": False,
            "metadata": {"graph": {}}}


RICH = [
    spec("resend_report",
         "Resend an already built report zip archive to a chat"),
    spec("zip_send",
         "Zip files then send the new archive to an active chat"),
    spec("document_pdf",
         "Build a PDF document from shaped sections and text"),
    spec("document_text",
         "Build a plain text document from shaped sections"),
]
TERSE = [spec("resend_report", "Resend a report."),
         spec("zip_send", "Zip and send.")]


class Tranche4ShapeTests(unittest.TestCase):
    def test_next_65_present_four_each(self):
        self.assertEqual(len(TRANCHE4), 65)
        self.assertEqual(len(set(TRANCHE4)), 65)
        self.assertEqual(len(PLAIN_WORD_EXAMPLES), 195)
        for name in TRANCHE4:
            examples = PLAIN_WORD_EXAMPLES[name]
            self.assertEqual(len(examples), 4, name)
            self.assertEqual(len(set(examples)), 4, name)

    def test_diversity_every_tranche4_tool(self):
        for name in TRANCHE4:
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
            for name in TRANCHE4]
        self.assertLess(sum(overlaps) / len(overlaps), 0.25)


class Tranche4AuditTests(unittest.TestCase):
    def test_rich_description_utterances_scored(self):
        out = paraphrase_specs(RICH, only="resend_report")
        row = out["rows"][0]
        self.assertEqual(len(row["utterances"]), 4)
        self.assertTrue(row["in_overlay"])
        self.assertGreaterEqual(row["reachable_utterances"], 1)

    def test_overlay_alone_earns_no_credit(self):
        out = paraphrase_specs(TERSE, only="resend_report")
        self.assertEqual(
            out["rows"][0]["reachable_utterances"], 0)

    def test_rival_pair_distinguishable_in_compiler(self):
        plan = compile_intent(
            "zip those files and send the archive to the chat",
            RICH)
        step = plan["steps"][0]
        self.assertEqual(step["candidates"][0]["tool"],
                         "zip_send")

    def test_missing_and_status_counts(self):
        out = paraphrase_specs(RICH)
        self.assertEqual(out["overlay_tools"], 195)
        self.assertEqual(len(out["missing_overlay_tools"]), 191)
        self.assertIn("shell_run",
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
