"""Plain-word census: declared-vs-reachable audit organ tests."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nomorals.tools.plain_word_census import (  # noqa: E402
    audit_specs,
    plain_word_census,
)


def spec(name, description="", examples=None, surfaces=None):
    graph = {}
    if surfaces is not None:
        graph["surfaces"] = surfaces
    return {"name": name, "description": description,
            "examples": examples or [], "parameters": {},
            "action_capabilities": {}, "capability": "agent.plan",
            "needs_brain": False,
            "metadata": {"graph": graph}}


SPECS = [
    spec("search_memory",
         "Search saved memory notes for matching passages",
         examples=["search memory for tide charts"],
         surfaces=["brain", "http", "telegram", "whatsapp"]),
    spec("summarise_text",
         "Summarise a long document into a short brief",
         examples=["summarise this long document"],
         surfaces=["brain", "http"]),
    spec("twin_alpha", "Open the shared twin panel view",
         examples=["open the twin panel"],
         surfaces=["brain", "http", "telegram", "whatsapp"]),
    spec("twin_beta", "Open the shared twin panel view",
         examples=["open the twin panel"],
         surfaces=["brain", "http", "telegram", "whatsapp"]),
    spec("zzqx_internal", "", examples=[]),
    spec("obscure_thing", "Xylophone quasar jamboree waltz",
         examples=[], surfaces=["brain"]),
]


class CensusTests(unittest.TestCase):
    def test_counts_add_up(self):
        audit = audit_specs(SPECS)
        self.assertEqual(audit["total"], len(SPECS))
        self.assertEqual(sum(audit["counts"].values()),
                         len(SPECS))

    def test_name_dependent_not_reachable(self):
        # "search memory for tide charts" only wins via its
        # internal-name words; independent probe fails (F1).
        out = plain_word_census("tool", tool="search_memory",
                                specs=SPECS)
        self.assertTrue(out["ok"])
        self.assertEqual(out["row"]["class"], "name_dependent")
        self.assertIn("name", " ".join(out["row"]["gaps"]))

    def test_reachable_independent_probe(self):
        out = plain_word_census("tool", tool="summarise_text",
                                specs=SPECS)
        self.assertEqual(out["row"]["class"], "reachable")

    def test_surface_parity_gap_named(self):
        out = plain_word_census("tool", tool="summarise_text",
                                specs=SPECS)
        gaps = " ".join(out["row"]["gaps"])
        self.assertIn("telegram", gaps)
        self.assertIn("whatsapp", gaps)

    def test_ambiguous_twins_not_guessed(self):
        audit = audit_specs(SPECS)
        twins = [r for r in audit["rows"]
                 if r["tool"].startswith("twin_")]
        self.assertTrue(all(r["class"] == "ambiguous"
                            for r in twins))
        self.assertTrue(all(r["rival"] for r in twins))

    def test_unknown_never_defaulted(self):
        out = plain_word_census("tool", tool="zzqx_internal",
                                specs=SPECS)
        self.assertEqual(out["row"]["class"], "unknown")
        self.assertIn("never", " ".join(out["row"]["gaps"]))

    def test_gaps_filter_and_pagination(self):
        out = plain_word_census("gaps", klass="unknown",
                                specs=SPECS)
        self.assertTrue(out["ok"])
        self.assertTrue(all(r["class"] == "unknown"
                            for r in out["rows"]))
        page = plain_word_census("census", offset=0, limit=2,
                                 specs=SPECS)
        self.assertEqual(len(page["rows"]), 2)
        self.assertEqual(page["next_offset"], 2)

    def test_parity_action(self):
        out = plain_word_census("parity", specs=SPECS)
        self.assertTrue(out["ok"])
        names = {r["tool"] for r in out["rows"]}
        self.assertIn("summarise_text", names)
        # Parity counts reachable rows only (F6): unknown and
        # name_dependent rows never inflate it.
        self.assertNotIn("search_memory", names)
        self.assertNotIn("zzqx_internal", names)
        self.assertGreaterEqual(out["surface_gaps"]["telegram"],
                                1)

    def test_handoff_composes_plain_word(self):
        out = plain_word_census("handoff", tool="search_memory",
                                specs=SPECS)
        self.assertTrue(out["ok"])
        self.assertIsNotNone(out["handoff"])
        self.assertIn("plan_hash", out["handoff"]["plan"])
        self.assertFalse(out["executed"])

    def test_handoff_refused_without_probe(self):
        out = plain_word_census("handoff", tool="zzqx_internal",
                                specs=SPECS)
        self.assertTrue(out["ok"])
        self.assertIsNone(out["handoff"])

    def test_caps_refuse_named(self):
        self.assertFalse(plain_word_census(
            "census", limit=0, specs=SPECS)["ok"])
        self.assertFalse(plain_word_census(
            "census", limit=201, specs=SPECS)["ok"])
        self.assertFalse(plain_word_census(
            "census", offset=-1, specs=SPECS)["ok"])
        self.assertFalse(plain_word_census(
            "bogus", specs=SPECS)["ok"])
        self.assertFalse(plain_word_census(
            "tool", tool="nope_missing", specs=SPECS)["ok"])

    def test_receipt_deterministic(self):
        a = audit_specs(SPECS)["receipt_hash"]
        b = audit_specs(list(reversed(SPECS)))["receipt_hash"]
        self.assertEqual(a, b)

    def test_status(self):
        out = plain_word_census("status")
        self.assertTrue(out["ok"])
        self.assertFalse(out["executed"])

    # --- Striker Breaker PR57 canaries F1-F11 ---
    def test_self_example_does_not_grade_itself(self):
        specs = [spec("plain_word_census",
                      "Audit registry reachability gaps",
                      examples=["plain word census"],
                      surfaces=["brain", "http"]),
                 spec("other_tool", "Cook rice and beans dinner",
                      examples=["cook rice dinner"],
                      surfaces=["brain", "http"])]
        row = [r for r in audit_specs(specs)["rows"] if r["tool"]=="plain_word_census"][0]
        self.assertNotEqual(row["class"], "reachable")
        nonsense = [spec("alpha_tool", "Manage calendar events",
                         examples=["flibberty gibbet snizzle"]),
                    spec("beta_tool", "Cook rice dinner meals",
                         examples=["cook rice dinner"])]
        row = [r for r in audit_specs(nonsense)["rows"] if r["tool"]=="alpha_tool"][0]
        self.assertNotEqual(row["class"], "reachable")

    def test_relative_margin_matches_compiler(self):
        # Winner by absolute margin but relative < 0.15 must be
        # ambiguous, same rule as compile_intent (F2).
        specs = [
            spec("alpha_tool",
                 " ".join(f"word{i}" for i in range(20)),
                 examples=[" ".join(f"word{i}" for i in range(20))]),
            spec("beta_tool",
                 " ".join(f"word{i}" for i in range(19)),
                 examples=[" ".join(f"word{i}" for i in range(19))]),
        ]
        row = audit_specs(specs)["rows"][0]
        self.assertEqual(row["class"], "ambiguous")
        self.assertLess(abs(row["margin"]), 0.15)
        self.assertGreater(row["margin_absolute"], 0.15)

    def test_rival_wins_and_handoff_wrong_tool(self):
        specs = [
            spec("target_tool", "Zebra quasar jamboree",
                 examples=["open the shared panel view"]),
            spec("rival_tool",
                 "Open the shared panel view controls",
                 examples=["open the shared panel view"]),
        ]
        audit = audit_specs(specs)
        target = [r for r in audit["rows"]
                  if r["tool"] == "target_tool"][0]
        self.assertEqual(target["class"], "rival_wins")
        out = plain_word_census("handoff", tool="target_tool",
                                specs=specs)
        self.assertFalse(out["handoff"]["composition_ready"])

    def test_no_top10_truncation(self):
        specs = [spec(f"twin_{i:02d}", "Open the shared twin panel",
                      examples=["open the twin panel"])
                 for i in range(12)]
        audit = audit_specs(specs)
        self.assertEqual(audit["counts"]["unreachable"], 0)
        last = audit["rows"][-1]
        self.assertEqual(last["rank"], 12)
        self.assertGreater(last["score"], 0)

    def test_later_example_tried(self):
        specs = [
            spec("alpha_tool", "Manage calendar schedule events",
                 examples=["open the shared panel",
                           "manage calendar schedule"]),
            spec("beta_tool", "Open the shared panel view",
                 examples=["open the shared panel"]),
        ]
        row = audit_specs(specs)["rows"][0]
        self.assertEqual(row["class"], "reachable")
        self.assertGreaterEqual(row["probes_tried"], 2)

    def test_denominator_provenance_and_malformed(self):
        specs = [spec("solo_tool", "Cook rice dinner",
                      examples=["cook rice dinner"]),
                 spec("solo_tool", "Duplicate entry here",
                      examples=["duplicate entry"]),
                 spec("__hidden__", "Hidden tick tool"),
                 {"description": "unnamed spec here"}]
        audit = audit_specs(specs)
        self.assertEqual(audit["total"], 1)
        self.assertEqual(audit["denominator"]["input_specs"], 4)
        self.assertEqual(
            audit["denominator"]["excluded"]["duplicate"],
            ["solo_tool"])
        self.assertEqual(
            audit["denominator"]["excluded"]["unnamed"], 1)
        self.assertFalse(plain_word_census(
            "census", specs="abc")["ok"])
        self.assertFalse(plain_word_census(
            "census", specs=123)["ok"])
        with self.assertRaises(ValueError):
            audit_specs([spec(f"t{i}") for i in range(5001)])

    def test_probe_secret_redacted(self):
        specs = [spec("alpha_tool", "Manage calendar events",
                      examples=["manage calendar token=hunter2x"])]
        out = plain_word_census("handoff", tool="alpha_tool",
                                specs=specs)
        self.assertNotIn("hunter2x", str(out["row"]))
        self.assertNotIn("hunter2x",
                         str(out["handoff"]["probe"]))

    def test_receipt_covers_surfaces(self):
        base = [spec("alpha_tool", "Manage calendar schedule",
                     examples=["manage calendar schedule"],
                     surfaces=["brain"])]
        changed = [spec("alpha_tool", "Manage calendar schedule",
                        examples=["manage calendar schedule"],
                        surfaces=["brain", "http", "telegram",
                                  "whatsapp"])]
        self.assertNotEqual(audit_specs(base)["receipt_hash"],
                            audit_specs(changed)["receipt_hash"])

    def test_graph_error_named(self):
        bad = spec("alpha_tool", "Manage calendar schedule",
                   examples=["manage calendar schedule"])
        bad["metadata"]["graph"]["surfaces"] = 123
        row = audit_specs([bad])["rows"][0]
        self.assertEqual(row["surfaces"]["status"], "error")
        self.assertIn("graph declarations error",
                      " ".join(row["gaps"]))

    def test_status_validates_caps(self):
        self.assertFalse(plain_word_census(
            "status", limit=201)["ok"])
        self.assertFalse(plain_word_census(
            "status", offset=True)["ok"])
        self.assertFalse(plain_word_census(
            "status", specs="abc")["ok"])

    def test_single_tool_partial_audit(self):
        out = plain_word_census("tool", tool="summarise_text",
                                specs=SPECS)
        self.assertTrue(out["partial_audit"])
        self.assertEqual(out["total"], len(SPECS))
        self.assertIn("specs_source", out)


if __name__ == "__main__":
    unittest.main()
