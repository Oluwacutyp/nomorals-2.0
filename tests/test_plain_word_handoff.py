"""Plain-word -> composition execution handoff packet."""
import copy
import unittest

from nomorals.tools.plain_word import (compile_intent,
                                       execution_handoff, plain_word)
from tests.test_plain_word import SPECS

WORDS = "search memory for tide charts then summarise the results"


class HandoffTests(unittest.TestCase):
    def test_ready_packet_brain_chain_and_goal(self):
        plan = compile_intent(WORDS, SPECS)
        packet = execution_handoff(plan)
        self.assertTrue(packet["ok"])
        self.assertEqual(packet["brain_chain"],
                         ["search_memory", "summarise_text"])
        self.assertEqual(packet["goal_artifacts"], ["text.summary"])
        self.assertFalse(packet["executed"])
        self.assertTrue(packet["handoff_id"])
        # composition_execution absent on this stack is named.
        kinds = {b["kind"] for b in packet["blockers"]}
        self.assertIn("composition_absent", kinds)
        self.assertEqual(packet["status"], "blocked")

    def test_authorize_strict_bool_never_executes(self):
        plan = compile_intent(WORDS, SPECS)
        self.assertFalse(execution_handoff(plan, authorize="yes")["ok"])
        packet = execution_handoff(plan, authorize=True)
        self.assertTrue(packet["authorization"]["authorized"])
        self.assertFalse(packet["executed"])

    def test_tampered_plan_refused_by_hash(self):
        plan = compile_intent(WORDS, SPECS)
        forged = copy.deepcopy(plan)
        forged["steps"][0]["tool"] = "card_arena"
        packet = execution_handoff(forged)
        self.assertIn("plan_hash_mismatch",
                      {b["kind"] for b in packet["blockers"]})
        self.assertEqual(packet["status"], "blocked")

    def test_ambiguous_and_unknown_block(self):
        plan = compile_intent("frobnicate the wibble gizmo", SPECS)
        packet = execution_handoff(plan, authorize=True)
        kinds = {b["kind"] for b in packet["blockers"]}
        self.assertIn("plan_not_ready", kinds)
        self.assertIn("open_question", kinds)
        self.assertEqual(packet["status"], "blocked")

    def test_unproven_edge_blocks(self):
        plan = compile_intent(
            "weather in Lagos then open the card arena", SPECS,
            answers={"player": "Anu"})
        packet = execution_handoff(plan)
        self.assertIn("edge_not_declared",
                      {b["kind"] for b in packet["blockers"]})

    def test_action_handoff_and_execute_refused(self):
        out = plain_word(action="handoff", text=WORDS, specs=SPECS,
                         goal="text.summary", have=["text.query"])
        self.assertTrue(out["ok"])
        self.assertEqual(out["goal"], "text.summary")
        self.assertEqual(out["have"], ["text.query"])
        self.assertFalse(plain_word(action="execute",
                                    text=WORDS, specs=SPECS)["ok"])

    def test_deterministic_handoff_id(self):
        a = execution_handoff(compile_intent(WORDS, SPECS))
        b = execution_handoff(compile_intent(WORDS, SPECS))
        self.assertEqual(a["handoff_id"], b["handoff_id"])


if __name__ == "__main__":
    unittest.main()
