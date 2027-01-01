"""Plain-word description/example paydown tests.

Tranche 1 overlay (65 tools) was selected under the
pre-Breaker census; PR57's fixed census strips name tokens
and excludes the examples field, so overlay examples earn
compiler-index credit, not independent census credit. The
paydown action diagnoses remaining gaps and simulates
description-vocabulary incorporation under that same
independent census.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nomorals.tools.plain_word import compile_intent  # noqa: E402
from nomorals.tools.plain_word_census import (  # noqa: E402
    _probes_for,
    audit_specs,
    paydown_specs,
    plain_word_census,
)
from nomorals.tools.plain_word_examples import (  # noqa: E402
    PLAIN_WORD_EXAMPLES,
    examples_for,
    merge_examples,
)

NON_TOOLS = {"file-index", "gateway", "module-warm", "router",
             "workspace"}


def spec(name, description="", examples=None, parameters=None,
         actions=None, graph=None):
    return {"name": name, "description": description,
            "examples": examples or [],
            "parameters": parameters or {},
            "action_capabilities": actions or {},
            "capability": "agent.plan", "needs_brain": False,
            "metadata": {"graph": graph or {}}}


ALPHA = spec(
    "alpha_tool", "Manage.", examples=["alpha tool"],
    parameters={"calendar_id": "str", "schedule_timezone": "str"},
    actions={"sync_calendar": "agent.plan"},
    graph={"inputs": ["calendar.events"],
           "outputs": ["schedule.report"],
           "surfaces": ["brain", "http"]})
BETA = spec("beta_tool", "Cook rice dinner meals",
            examples=["cook rice dinner"])
ZZQX = spec("zzqx_empty", "")
SPECS = [ALPHA, BETA, ZZQX]


class OverlayTests(unittest.TestCase):
    def test_tranche_shape(self):
        self.assertEqual(len(PLAIN_WORD_EXAMPLES), 195)
        self.assertFalse(NON_TOOLS & set(PLAIN_WORD_EXAMPLES))
        for name, examples in PLAIN_WORD_EXAMPLES.items():
            self.assertEqual(len(examples), 4, name)
            self.assertEqual(len(set(examples)), 4, name)
            for example in examples:
                self.assertGreaterEqual(len(example.split()), 4,
                                        (name, example))

    def test_merge_site_first_dedupes(self):
        site = ["commit only these scoped paths to git",
                "my own site example"]
        merged = merge_examples("git_commit", site)
        self.assertEqual(merged[:2], site)
        self.assertEqual(len(merged), 5)
        self.assertEqual(merge_examples("no_such_tool", site), site)
        self.assertEqual(examples_for("no_such_tool"), ())

    def test_merge_drops_blank_and_non_string(self):
        merged = merge_examples("dj", ["", "  ", None, 7])
        self.assertEqual(merged, list(examples_for("dj")))


class ProbeTests(unittest.TestCase):
    def test_decimal_description_not_unknown(self):
        probes = _probes_for(spec(
            "phone_like",
            "Phone intelligence: E.164 normalisation and "
            "country-code mapping."))
        self.assertEqual(probes[0]["source"], "description")
        self.assertIn("164", probes[0]["text"])

    def test_short_opening_clause_accumulates(self):
        probes = _probes_for(spec(
            "sheet_like",
            "Build a spreadsheet (.xlsx) from shaped content: "
            "one worksheet per table."))
        self.assertEqual(probes[0]["source"], "description")
        self.assertIn("spreadsheet", probes[0]["text"])

    def test_overlay_example_is_probe(self):
        probes = _probes_for(spec("telegram_unban",
                                  "Unban a user."))
        self.assertEqual(probes[0]["source"], "example")
        self.assertEqual(probes[0]["text"],
                         examples_for("telegram_unban")[0])

    def test_truly_empty_stays_unknown(self):
        self.assertEqual(_probes_for(spec("zzqx_empty", "")), [])


class IndependentCensusTests(unittest.TestCase):
    def test_overlay_alone_earns_no_independent_credit(self):
        specs = [spec("telegram_unban", "Unban a user."),
                 spec("telegram_promote",
                      "Promote a user to admin.")]
        row = [r for r in audit_specs(specs)["rows"]
               if r["tool"] == "telegram_unban"][0]
        self.assertNotEqual(row["class"], "reachable")

    def test_compiler_overlay_dedupes_site_example(self):
        # Site example identical to an overlay utterance must not
        # double-count: merge is site-first with dedupe, and the
        # candidate still matches on the examples field.
        overlay = examples_for("git_commit")
        self.assertTrue(overlay)
        specs = [spec("git_commit", "Commit.",
                      examples=[overlay[0]]),
                 spec("evolve_git",
                      "Branch control for evolution commits.")]
        plan = compile_intent(overlay[0], specs)
        step = plan["steps"][0]
        self.assertEqual(step["candidates"][0]["tool"],
                         "git_commit")
        self.assertIn("examples",
                      step["candidates"][0]["matched"])

    def test_registry_imports_merge_examples(self):
        # Registry registration applies the same overlay; the
        # import chain must resolve in a clean tree.
        from nomorals.tools import registry as registry_mod
        self.assertIs(registry_mod.merge_examples, merge_examples)

    def test_rich_description_reaches_independently(self):
        specs = [
            spec("telegram_unban",
                 "Remove the ban restriction from a group user"),
            spec("telegram_promote",
                 "Make a group member an admin")]
        row = [r for r in audit_specs(specs)["rows"]
               if r["tool"] == "telegram_unban"][0]
        self.assertEqual(row["class"], "reachable")

    def test_compiler_uses_overlay_examples(self):
        specs = [spec("git_commit", "Commit."),
                 spec("evolve_git",
                      "Branch control for evolution commits.")]
        plan = compile_intent(
            "commit only these scoped paths to git", specs)
        step = plan["steps"][0]
        self.assertEqual(step["candidates"][0]["tool"],
                         "git_commit")
        self.assertIn("examples",
                      step["candidates"][0]["matched"])


class PaydownTests(unittest.TestCase):
    def test_diagnosis_causes_and_proposal_sources(self):
        out = plain_word_census("paydown", tool="alpha_tool",
                                specs=SPECS)
        self.assertTrue(out["ok"], out)
        row = out["rows"][0]
        self.assertIn("thin_description", row["causes"])
        self.assertIn("examples_name_only", row["causes"])
        self.assertTrue(row["fixable_from_declared_metadata"])
        self.assertFalse(row["human_authoring_required"])
        sources = {r["source"]
                   for r in row["vocabulary_proposal"]}
        self.assertTrue(sources <= {"actions", "parameters",
                                    "graph"})
        tokens = {r["token"] for r in row["vocabulary_proposal"]}
        self.assertIn("calendar", tokens)
        self.assertNotIn("alpha", tokens)
        self.assertEqual(row["proposal_kind"],
                         "vocabulary_not_prose")
        self.assertTrue(row["authoring_required"])
        self.assertFalse(out["executed"])

    def test_simulation_improves_and_never_mutates(self):
        before_desc = ALPHA["description"]
        before_examples = list(ALPHA["examples"])
        out = plain_word_census("paydown", tool="alpha_tool",
                                specs=SPECS)
        sim = out["rows"][0]["simulation"]
        self.assertTrue(sim["simulated"])
        for label in ("example_only", "description_only",
                      "both"):
            self.assertIn("class", sim[label])
        self.assertTrue(sim["improved"], sim)
        self.assertTrue(sim["reachable_after_both"], sim)
        self.assertEqual(ALPHA["description"], before_desc)
        self.assertEqual(ALPHA["examples"], before_examples)

    def test_human_authoring_required_named(self):
        out = plain_word_census("paydown", tool="zzqx_empty",
                                specs=SPECS)
        row = out["rows"][0]
        self.assertIn("no_description", row["causes"])
        self.assertIn("no_examples", row["causes"])
        self.assertTrue(row["human_authoring_required"])
        self.assertFalse(row["simulation"]["simulated"])
        self.assertIn("human authoring",
                      row["simulation"]["reason"])

    def test_queue_order_filter_pagination_counts(self):
        out = plain_word_census("paydown", specs=SPECS)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["gap_total"], 2)
        self.assertEqual(out["cause_counts"]["no_description"], 1)
        self.assertEqual(out["human_authoring_required"], 1)
        self.assertEqual(out["fixable"], 1)
        page = plain_word_census("paydown", specs=SPECS,
                                 offset=0, limit=1)
        self.assertEqual(len(page["rows"]), 1)
        self.assertEqual(page["next_offset"], 1)
        only_unknown = plain_word_census(
            "paydown", klass="unknown", specs=SPECS)
        self.assertTrue(all(r["class"] == "unknown"
                            for r in only_unknown["rows"]))

    def test_paydown_refusals_named(self):
        self.assertFalse(plain_word_census(
            "paydown", klass="reachable", specs=SPECS)["ok"])
        self.assertFalse(plain_word_census(
            "paydown", klass="bogus", specs=SPECS)["ok"])
        self.assertFalse(plain_word_census(
            "paydown", tool="beta_tool", specs=SPECS)["ok"])
        self.assertFalse(plain_word_census(
            "paydown", limit=0, specs=SPECS)["ok"])

    def test_receipt_deterministic(self):
        a = paydown_specs(SPECS)["receipt_hash"]
        b = paydown_specs(list(reversed(SPECS)))["receipt_hash"]
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
