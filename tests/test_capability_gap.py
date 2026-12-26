"""Seed-fault tests for the capability-gap solver.

Every verdict kind is pinned red/green: compose only on a real exact
cover, build only for buildable missing needs, honest blocker for
credential / refused-build, unknown never guessed into a compose.
"""
import unittest

from nomorals.agents.capability_gap import check_ledger, solve_capability_gap


def organ(name, provides, **kw):
    base = {"name": name, "provides": provides, "requires": [],
            "state": "registered", "trust": "trusted",
            "health": "ok", "credential": "none"}
    base.update(kw)
    return base


REQ = {"capability": "voice_room", "needs": ["audio_mix", "presence"]}


class ComposeTests(unittest.TestCase):
    def test_exact_cover_composes(self):
        inv = [organ("mixer", ["audio_mix"]), organ("roster", ["presence"])]
        out = solve_capability_gap(REQ, inv)
        self.assertEqual(out["verdict"], "compose_from_existing")
        self.assertEqual([l["name"] for l in out["compose_legs"]],
                         ["mixer", "roster"])
        self.assertTrue(out["proof_obligations"])

    def test_one_organ_cover_preferred(self):
        inv = [organ("room", ["audio_mix", "presence"]),
               organ("mixer", ["audio_mix"])]
        out = solve_capability_gap(REQ, inv)
        self.assertEqual([l["name"] for l in out["compose_legs"]], ["room"])

    def test_requires_chain_expands_and_composes(self):
        inv = [organ("mixer", ["audio_mix"], requires=["codec"]),
               organ("roster", ["presence"]), organ("codec", ["codec"])]
        out = solve_capability_gap(REQ, inv)
        self.assertEqual(out["verdict"], "compose_from_existing")
        self.assertIn("codec", out["expanded_needs"])

    def test_degraded_accepted_named(self):
        inv = [organ("mixer", ["audio_mix"], health="degraded"),
               organ("roster", ["presence"])]
        out = solve_capability_gap(REQ, inv, {"allow_degraded": True})
        self.assertEqual(out["verdict"], "compose_from_existing")
        self.assertEqual(out["degraded_legs"], ["mixer"])

    def test_untrusted_accepted_named_sandboxed(self):
        inv = [organ("mixer", ["audio_mix"], trust="untrusted"),
               organ("roster", ["presence"])]
        out = solve_capability_gap(REQ, inv, {"allow_untrusted": True})
        self.assertEqual(out["verdict"], "compose_from_existing")
        self.assertEqual(out["untrusted_legs"], ["mixer"])
        self.assertTrue(any("never instruction" in o
                            for o in out["proof_obligations"]))

    def test_held_credential_composes(self):
        inv = [organ("mixer", ["audio_mix"], credential="held"),
               organ("roster", ["presence"])]
        self.assertEqual(solve_capability_gap(REQ, inv)["verdict"],
                         "compose_from_existing")


class BuildTests(unittest.TestCase):
    def test_missing_need_builds_partial_named(self):
        inv = [organ("mixer", ["audio_mix"])]
        out = solve_capability_gap(REQ, inv)
        self.assertEqual(out["verdict"], "build_new_organ")
        self.assertTrue(out["partial"])
        self.assertEqual(out["missing_needs"], ["presence"])
        self.assertEqual(out["new_organ_spec"]["provides"], ["presence"])
        self.assertTrue(any("assert-red" in o
                            for o in out["proof_obligations"]))

    def test_empty_inventory_builds_all(self):
        out = solve_capability_gap(REQ, [])
        self.assertEqual(out["verdict"], "build_new_organ")
        self.assertFalse(out["partial"])
        self.assertEqual(out["missing_needs"], ["audio_mix", "presence"])

    def test_library_only_is_wiring_build_not_compose(self):
        inv = [organ("mixer", ["audio_mix"], state="library"),
               organ("roster", ["presence"])]
        out = solve_capability_gap(REQ, inv)
        self.assertEqual(out["verdict"], "build_new_organ")
        self.assertEqual(out["wiring_needs"], {"audio_mix": ["mixer"]})
        self.assertTrue(out["new_organ_spec"]["wiring_only"])

    def test_hostile_only_replaced_by_build(self):
        inv = [organ("mixer", ["audio_mix"], trust="untrusted"),
               organ("roster", ["presence"])]
        out = solve_capability_gap(REQ, inv)
        self.assertEqual(out["verdict"], "build_new_organ")
        self.assertIn("audio_mix", out["hard_blocked_needs"])

    def test_degraded_only_replaced_by_build(self):
        inv = [organ("mixer", ["audio_mix"], health="degraded"),
               organ("roster", ["presence"])]
        self.assertEqual(solve_capability_gap(REQ, inv)["verdict"],
                         "build_new_organ")

    def test_unknown_state_never_guessed_compose(self):
        inv = [organ("mixer", ["audio_mix"], state="unknown"),
               organ("roster", ["presence"])]
        out = solve_capability_gap(REQ, inv)
        self.assertNotEqual(out["verdict"], "compose_from_existing")
        self.assertEqual(out["verdict"], "build_new_organ")
        blocked = {b["name"]: b["reasons"] for b in out["blocked_organs"]}
        self.assertIn("unknown_state", blocked["mixer"])

    def test_down_organ_not_a_leg(self):
        inv = [organ("mixer", ["audio_mix"], health="down"),
               organ("roster", ["presence"])]
        self.assertEqual(solve_capability_gap(REQ, inv)["verdict"],
                         "build_new_organ")


class BlockerTests(unittest.TestCase):
    def test_credential_missing_honest_blocker(self):
        inv = [organ("mixer", ["audio_mix"], credential="missing"),
               organ("roster", ["presence"])]
        out = solve_capability_gap(REQ, inv)
        self.assertEqual(out["verdict"], "honest_blocker")
        self.assertEqual(out["blocker"]["kind"], "credential_missing")
        self.assertEqual(out["blocker"]["needs"], ["audio_mix"])
        self.assertIn("secure credential flow", out["blocker"]["supplied_by"])

    def test_build_refused_blocker(self):
        out = solve_capability_gap(REQ, [], {"allow_build": False})
        self.assertEqual(out["verdict"], "honest_blocker")
        self.assertEqual(out["blocker"]["kind"], "build_not_allowed")

    def test_unknown_trust_plus_no_build_blocks(self):
        inv = [organ("mixer", ["audio_mix"], trust="unknown"),
               organ("roster", ["presence"])]
        out = solve_capability_gap(REQ, inv, {"allow_build": False})
        self.assertEqual(out["verdict"], "honest_blocker")

    def test_blocker_proof_obligations_named(self):
        out = solve_capability_gap(REQ, [], {"allow_build": False})
        self.assertTrue(any("never partially faked" in o
                            for o in out["proof_obligations"]))


class RefusalTests(unittest.TestCase):
    def test_garbage_request(self):
        self.assertEqual(solve_capability_gap("x", [])["verdict"], "bad_input")

    def test_empty_capability(self):
        out = solve_capability_gap({"capability": " ", "needs": ["a"]}, [])
        self.assertEqual((out["verdict"], out["field"]),
                         ("bad_input", "capability"))

    def test_duplicate_needs(self):
        out = solve_capability_gap(
            {"capability": "c", "needs": ["a", "a"]}, [])
        self.assertEqual(out["field"], "needs")

    def test_no_needs_never_compose(self):
        out = solve_capability_gap({"capability": "c", "needs": []}, [])
        self.assertEqual(out["verdict"], "no_needs")

    def test_duplicate_organ_names(self):
        inv = [organ("mixer", ["audio_mix"]), organ("mixer", ["presence"])]
        self.assertEqual(solve_capability_gap(REQ, inv)["verdict"],
                         "bad_input")

    def test_bad_state_value(self):
        inv = [organ("mixer", ["audio_mix"], state="sorta")]
        out = solve_capability_gap(REQ, inv)
        self.assertEqual(out["field"], "inventory[0].state")

    def test_unknown_constraint(self):
        out = solve_capability_gap(REQ, [], {"allow_magic": True})
        self.assertEqual(out["verdict"], "bad_input")

    def test_non_bool_constraint(self):
        out = solve_capability_gap(REQ, [], {"allow_build": "yes"})
        self.assertEqual(out["verdict"], "bad_input")


class IdentityLedgerTests(unittest.TestCase):
    def test_identity_order_invariant(self):
        a = solve_capability_gap(
            REQ, [organ("mixer", ["audio_mix"]),
                  organ("roster", ["presence"])])
        b = solve_capability_gap(
            {"capability": "voice_room", "needs": ["presence", "audio_mix"]},
            [organ("roster", ["presence"]), organ("mixer", ["audio_mix"])])
        self.assertEqual(a["identity"], b["identity"])

    def test_identity_changes_with_inventory(self):
        a = solve_capability_gap(REQ, [])
        b = solve_capability_gap(REQ, [organ("mixer", ["audio_mix"])])
        self.assertNotEqual(a["identity"], b["identity"])

    def test_ledger_improvement_ok(self):
        out = check_ledger({"x": "honest_blocker"},
                           {"x": "compose_from_existing"})
        self.assertEqual(out["verdict"], "ledger_ok")
        self.assertEqual(out["improvements"], ["x"])

    def test_ledger_regression_caught(self):
        out = check_ledger({"x": "compose_from_existing", "y": "build_new_organ"},
                           {"x": "honest_blocker", "y": "compose_from_existing"})
        self.assertEqual(out["verdict"], "ledger_regression")
        self.assertEqual(out["regressions"][0]["identity"], "x")

    def test_ledger_unknown_and_missing_named(self):
        out = check_ledger({"x": "build_new_organ"},
                           {"z": "build_new_organ"})
        self.assertEqual(out["unknown_identities"], ["z"])
        self.assertEqual(out["missing_identities"], ["x"])

    def test_ledger_empty_never_clean(self):
        self.assertEqual(check_ledger({}, {})["verdict"], "no_sites")

    def test_ledger_garbage_verdict(self):
        self.assertEqual(check_ledger({"x": "fine"}, {})["verdict"],
                         "bad_input")


class SeedFaultTests(unittest.TestCase):
    """Assert-red seeds: faults the solver must catch, then green."""

    def test_seed_missing_need_must_not_compose(self):
        red = solve_capability_gap(REQ, [organ("mixer", ["audio_mix"])])
        self.assertNotEqual(red["verdict"], "compose_from_existing")
        green = solve_capability_gap(
            REQ, [organ("mixer", ["audio_mix"]),
                  organ("roster", ["presence"])])
        self.assertEqual(green["verdict"], "compose_from_existing")

    def test_seed_credential_must_not_build_around(self):
        red = solve_capability_gap(
            REQ, [organ("mixer", ["audio_mix"], credential="missing"),
                  organ("roster", ["presence"])])
        self.assertEqual(red["verdict"], "honest_blocker")
        green = solve_capability_gap(
            REQ, [organ("mixer", ["audio_mix"], credential="held"),
                  organ("roster", ["presence"])])
        self.assertEqual(green["verdict"], "compose_from_existing")

    def test_seed_unknown_must_not_compose(self):
        for field in ("state", "trust", "health", "credential"):
            inv = [organ("mixer", ["audio_mix"], **{field: "unknown"}),
                   organ("roster", ["presence"])]
            self.assertNotEqual(
                solve_capability_gap(REQ, inv)["verdict"],
                "compose_from_existing", field)


if __name__ == "__main__":
    unittest.main()
