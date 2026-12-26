"""Plain-word intent compiler: entities, ambiguity, parity, honesty."""
import unittest

from nomorals.tools.plain_word import (compile_intent, extract_entities,
                                       plain_word, render_plan)


def spec(name, description, parameters=None, examples=None,
         inputs=None, outputs=None):
    graph = {}
    if inputs is not None:
        graph["inputs"] = inputs
    if outputs is not None:
        graph["outputs"] = outputs
    return {"name": name, "description": description,
            "capability": "agent.plan", "needs_brain": False,
            "parameters": parameters or {}, "examples": examples or [],
            "action_capabilities": {}, "metadata": {"graph": graph},
            "annotations": {"idempotent": True}}


SPECS = [
    spec("search_memory", "search memory notes for a query",
         {"query": "str"}, ["search memory for tide charts"],
         inputs=["text.query"], outputs=["search.results"]),
    spec("summarise_text", "summarise text into a short summary",
         {"text": "str"}, ["summarise the results"],
         inputs=["search.results"], outputs=["text.summary"]),
    spec("card_arena", "anime card game packs collection trades",
         {"player": "str"}, ["open the card arena"],
         inputs=["game.player"], outputs=["game.card"]),
    spec("weather_now", "weather forecast for a city",
         {"city": "str"}, ["weather in Lagos"]),
]


class PlainWordTests(unittest.TestCase):
    def test_entities_typed(self):
        out = extract_entities(
            "mail anu@example.com about https://x.test/a on 2026-12-26 "
            "at 09:30, budget $50, tag #tide @anu limit=5")
        kinds = {e["kind"] for e in out["entities"]}
        self.assertTrue({"email", "url", "date", "time", "money",
                         "tag", "handle", "key_value"} <= kinds)

    def test_secret_redacted_named(self):
        out = extract_entities("login password=hunter2 token: abc123")
        self.assertNotIn("hunter2", out["text"])
        self.assertNotIn("abc123", out["text"])
        self.assertEqual(out["redactions"], ["password", "token"])

    def test_compile_multi_clause_plan_receipt(self):
        plan = compile_intent(
            "search memory for tide charts then summarise the results",
            SPECS)
        self.assertTrue(plan["ok"])
        self.assertEqual([s["tool"] for s in plan["steps"]],
                         ["search_memory", "summarise_text"])
        self.assertFalse(plan["executed"])
        self.assertEqual(plan["edges"][0]["status"], "declared")
        self.assertEqual(plan["edges"][0]["shared_artifacts"],
                         ["search.results"])
        hashes = [s["receipt_hash"] for s in plan["steps"]]
        self.assertEqual(len(set(hashes)), 2)
        self.assertTrue(plan["plan_hash"])

    def test_unknown_clause_named_not_guessed(self):
        plan = compile_intent("frobnicate the wibble gizmo", SPECS)
        self.assertEqual(plan["status"], "needs_clarification")
        self.assertIsNone(plan["steps"][0]["tool"])
        self.assertEqual(plan["unknowns"][0]["kind"], "no_candidate")
        self.assertTrue(plan["questions"])

    def test_missing_parameter_asked_not_defaulted(self):
        plan = compile_intent("open the card arena", SPECS)
        step = plan["steps"][0]
        self.assertEqual(step["tool"], "card_arena")
        self.assertEqual(step["status"], "needs_parameters")
        self.assertIn("player",
                      step["parameters"]["unfilled_parameters"])
        self.assertTrue(any(q.get("parameter") == "player"
                            for q in plan["questions"]))

    def test_answer_fills_parameter(self):
        plan = compile_intent("open the card arena", SPECS,
                              answers={"player": "Anu"})
        step = plan["steps"][0]
        self.assertEqual(step["parameters"]["filled"]["player"], "Anu")
        self.assertEqual(
            step["parameters"]["provenance"]["player"],
            "caller-answer")

    def test_ambiguity_asks_with_options(self):
        twins = [spec("alpha_search", "search things quickly",
                      {"query": "str"}),
                 spec("beta_search", "search things quickly",
                      {"query": "str"})]
        plan = compile_intent("search things quickly", twins)
        self.assertEqual(plan["steps"][0]["status"], "ambiguous")
        self.assertEqual(len(plan["questions"][0]["options"]), 2)

    def test_caps_refuse_named(self):
        self.assertFalse(compile_intent("x" * 2001, SPECS)["ok"])
        self.assertFalse(compile_intent(
            " then ".join(["search memory"] * 9), SPECS)["ok"])
        self.assertFalse(compile_intent(
            "search memory", SPECS, max_candidates=99)["ok"])
        self.assertFalse(compile_intent(
            "search memory", SPECS, surface="sms")["ok"])

    def test_empty_and_no_registry_named(self):
        self.assertFalse(compile_intent("", SPECS)["ok"])
        out = compile_intent("search memory", [])
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "no_registry")

    def test_surface_parity_same_plan_hash(self):
        out = plain_word(action="parity",
                         text="search memory for tide charts",
                         specs=SPECS)
        self.assertTrue(out["ok"])
        self.assertEqual(set(out["renders"]),
                         {"plain", "telegram", "whatsapp", "http",
                          "brain"})
        for rendered in out["renders"].values():
            self.assertIn("search_memory", rendered)
            self.assertIn(out["plan_hash"][:12], rendered)

    def test_render_unknown_surface_named(self):
        plan = compile_intent("search memory for tide", SPECS)
        self.assertIn("unknown surface",
                      render_plan(plan, "carrier-pigeon"))

    def test_status_and_bad_action(self):
        self.assertTrue(plain_word(action="status")["ok"])
        self.assertFalse(plain_word(action="execute")["ok"])

    def test_candidate_scores_explained(self):
        plan = compile_intent("search memory for tide charts", SPECS)
        best = plan["steps"][0]["candidates"][0]
        self.assertEqual(best["tool"], "search_memory")
        self.assertTrue(best["matched"])

    def test_deterministic_same_words_same_hash(self):
        a = compile_intent("search memory for tide charts", SPECS)
        b = compile_intent("search memory for tide charts", SPECS)
        self.assertEqual(a["plan_hash"], b["plan_hash"])

    # --- Striker Breaker canaries F1-F5 (head bd6ee56) ---
    def test_f1_no_cross_clause_parameter_leakage(self):
        specs = [spec("alpha_search", "alpha search",
                      {"query": "str", "limit": "int"}),
                 spec("beta_send", "beta send",
                      {"email": "str", "limit": "int"})]
        plan = compile_intent(
            "alpha search limit=5 then beta send bob@example.com",
            specs)
        self.assertEqual(
            plan["steps"][0]["parameters"]["filled"]["limit"], "5")
        self.assertNotIn(
            "limit", plan["steps"][1]["parameters"]["filled"])
        self.assertIn(
            "limit",
            plan["steps"][1]["parameters"]["unfilled_parameters"])

    def test_f2_secret_shapes_redacted(self):
        for text, secret in [
                ("password is hunter2", "hunter2"),
                ("Bearer abc123token", "abc123token"),
                ("api key xyz789secret", "xyz789secret"),
                ("token: abc123", "abc123")]:
            out = extract_entities(text)
            self.assertNotIn(secret, out["text"], text)
            self.assertTrue(out["redactions"], text)
            plan = compile_intent("search memory " + text, SPECS)
            self.assertNotIn(secret, str(plan), text)

    def test_f2_secret_answer_redacted(self):
        specs = [spec("card_arena", "open card arena",
                      {"password": "str"})]
        plan = compile_intent("open card arena", specs,
                              answers={"password": "hunter2"})
        self.assertNotIn("hunter2", str(plan))
        self.assertIn("password", plan["redactions"])


    def test_secret_label_space_json_url_shapes(self):
        # Striker PR69 Break 1 shapes at compiler level; nested
        # answers covered by test_f2_nested_answers_* above.
        for text, secret in [
                ("password hunter2x", "hunter2x"),
                ("token hunter2x", "hunter2x"),
                ("secret hunter2x", "hunter2x"),
                ("authorization hunter2x", "hunter2x"),
                ('"password": "hunter2x"', "hunter2x"),
                ("https://user:hunter2x@example.com/p", "hunter2x"),
                ("password is: hunter2x", "hunter2x"),
                ("Bearer: hunter2x", "hunter2x"),
                ("otp 123456", "123456"),
                ("my password hunter2x", "hunter2x")]:
            out = extract_entities(text)
            self.assertNotIn(secret, out["text"], text)
            self.assertTrue(out["redactions"], text)
            plan = compile_intent("search memory " + text, SPECS)
            self.assertNotIn(secret, str(plan), text)

    def test_secret_recheck_shapes_redacted(self):
        # Striker PR69 re-check (head 10b91b7) four leak
        # families + minors: JSON numeric values, Basic
        # authorization, non-https / token-only userinfo,
        # redaction-label leak, fullwidth colon, cookie.
        for text, secret in [
                ('{"otp": 123456}', "123456"),
                ('{"token": 987654321}', "987654321"),
                ('{"pin": 4321}', "4321"),
                ("{'otp':123456}", "123456"),
                ("authorization: Basic dXNlcjpodW50ZXIyeA==",
                 "dXNlcjpodW50ZXIyeA"),
                ("authorization Basic dXNlcjpodW50ZXIyeA==",
                 "dXNlcjpodW50ZXIyeA"),
                ("postgres://user:hunter2x@host/db", "hunter2x"),
                ("ftp://user:hunter2x@host/p", "hunter2x"),
                ("redis://:hunter2x@host:6379", "hunter2x"),
                ("https://hunter2x@example.com/p", "hunter2x"),
                ("password\uff1ahunter2x", "hunter2x"),
                ("cookie: session=hunter2x", "hunter2x")]:
            out = extract_entities(text)
            self.assertNotIn(secret, out["text"], text)
            self.assertTrue(out["redactions"], text)
            plan = compile_intent("search memory " + text, SPECS)
            self.assertNotIn(secret, str(plan), text)
            self.assertNotIn(secret, plan["rendered"], text)
        # Nested answers: JSON-numeric / Basic / userinfo
        # strings, numeric secret value, secret-shaped key
        # whose raw form must not leak via the label itself.
        for answers in (
                {"query": '{"otp": 123456}'},
                {"query": "authorization: Basic "
                          "dXNlcjpodW50ZXIyeA=="},
                {"query": "postgres://user:hunter2x@host/db"},
                {"query": {"otp": 123456}},
                {"query": {"password hunter2x": "x"}},
                {"query": {"password hunter2x": 123}}):
            plan = compile_intent("search memory", SPECS,
                                  answers=answers)
            for secret in ("123456", "dXNlcjpodW50ZXIyeA",
                           "hunter2x"):
                self.assertNotIn(secret, str(plan),
                                 repr(answers))
            self.assertTrue(plan["redactions"], repr(answers))
            self.assertTrue(
                all("hunter2x" not in label
                    for label in plan["redactions"]))

    def test_f3_ambiguous_tool_and_edge_unresolved(self):
        twins = [spec("alpha_search", "search things quickly",
                      {"query": "str"}, outputs=["search.results"]),
                 spec("beta_search", "search things quickly",
                      {"query": "str"}, outputs=["search.results"]),
                 spec("summarise_text", "summarise results",
                      {"text": "str"}, inputs=["search.results"])]
        plan = compile_intent(
            "search things quickly then summarise results", twins)
        self.assertEqual(plan["steps"][0]["status"], "ambiguous")
        self.assertIsNone(plan["steps"][0]["tool"])
        self.assertEqual(plan["edges"][0]["status"], "unknown")

    def test_f4_parity_independent_compilation(self):
        out = plain_word(action="parity",
                         text="search memory for tide charts",
                         specs=SPECS)
        self.assertTrue(out["parity_identical"])
        self.assertEqual(len(set(out["surface_plan_hashes"].values())),
                         1)
        self.assertIn("/plain", out["handler_wiring"])

    def test_f5_graph_error_named(self):
        bad = spec("bad_tool", "bad tool things")
        bad["metadata"]["graph"] = {"inputs": 123}
        plan = compile_intent("bad tool things", [bad])
        kinds = {u["kind"] for u in plan["unknowns"]}
        self.assertIn("graph_error", kinds)
        self.assertIn(
            "_error", plan["steps"][0]["graph_unknown_dimensions"])

    # --- Striker re-audit canaries (head 045494e, comment
    # 8085363928): F2 variants + nested answers, F5 ambiguous ---
    def test_f2_secret_label_variants_redacted(self):
        cases = [
            ("password is: hunter2", "hunter2"),
            ("password: is hunter2", "hunter2"),
            ("Bearer: abc123token", "abc123token"),
            ("token abc123token", "abc123token"),
            ("token value abc123token", "abc123token"),
            ("otp 123456", "123456"),
            ("otp code is 123456", "123456"),
            ("authorization abc123token", "abc123token"),
            ("authorization: Bearer abc123token", "abc123token"),
            ("my password hunter2", "hunter2"),
            ("my password value hunter2", "hunter2"),
            ("api key is: xyz789secret", "xyz789secret"),
            ("pin 4321", "4321"),
            ("secret xyz789secret", "xyz789secret"),
        ]
        for text, secret in cases:
            out = extract_entities(text)
            self.assertNotIn(secret, out["text"], text)
            self.assertTrue(out["redactions"], text)
            plan = compile_intent("search memory " + text, SPECS)
            self.assertNotIn(secret, str(plan), text)
            self.assertNotIn(secret, plan["rendered"], text)
            self.assertTrue(plan["redactions"], text)

    def test_f2_prose_after_label_not_redacted(self):
        out = extract_entities("password reset help and token count")
        self.assertIn("reset", out["text"])
        self.assertIn("count", out["text"])
        self.assertEqual(out["redactions"], [])

    def test_f2_nested_answers_redacted_recursively(self):
        specs = [spec("search_memory", "search memory",
                      {"query": "str"})]
        for answers in (
                {"query": {"password": "hunter2"}},
                {"query": {"nested": {"api_token": "abc123token"}}},
                {"query": ["password is hunter2"]},
                {"query": ("otp 123456",)},
                {"query": {"items": [{"authorization": "abc123"}]}}):
            plan = compile_intent("search memory", specs,
                                  answers=answers)
            blob = str(plan)
            for secret in ("hunter2", "abc123token", "123456",
                           "abc123"):
                self.assertNotIn(secret, blob, repr(answers))
            self.assertNotIn("hunter2", plan["rendered"])
            self.assertTrue(plan["redactions"], repr(answers))
            filled = plan["steps"][0]["parameters"]["filled"]["query"]
            self.assertIn("[redacted]", str(filled))

    def test_f5_ambiguous_graph_error_named_in_unknowns(self):
        twins = [spec("alpha_search", "search things quickly",
                      {"query": "str"}),
                 spec("beta_search", "search things quickly",
                      {"query": "str"})]
        twins[0]["metadata"]["graph"] = {"inputs": 123}
        plan = compile_intent("search things quickly", twins)
        step = plan["steps"][0]
        self.assertEqual(step["status"], "ambiguous")
        self.assertIsNone(step["tool"])
        graph_errors = [u for u in plan["unknowns"]
                        if u["kind"] == "graph_error"]
        self.assertEqual(len(graph_errors), 1)
        self.assertEqual(graph_errors[0]["tool"], "alpha_search")
        self.assertIn("_error", step["graph_unknown_dimensions"])



if __name__ == "__main__":
    unittest.main()
