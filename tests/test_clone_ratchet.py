import unittest

from nomorals.agents.clone_ratchet import (
    check_ratchet,
    make_baseline,
    scan_clones,
    validate_baseline_transition,
)

A = ("def f(x):\n    y = x + 1\n    z = y * 2\n"
     "    if z > 10:\n        return z - 1\n    return z + 1\n")
B = ("def g(q):\n    r = q + 1\n    s = r * 2\n"
     "    if s > 10:\n        return s - 1\n    return s + 1\n")  # renamed
C = ("def h(x):\n    y = x + 2\n    z = y * 2\n"
     "    if z > 10:\n        return z - 1\n    return z + 1\n")  # literal
D = ("def k(x):\n    y = x + 3\n    z = y * 3\n"
     "    if z > 20:\n        return z - 3\n    return z + 3\n")  # literal
ASYNC_B = "async " + B
TODAY = "2026-12-26"


class T(unittest.TestCase):
    # --- levels kept separate -------------------------------------------
    def test_renamed_clone_found(self):
        r = scan_clones({"a.py": A, "b.py": B})
        self.assertEqual(r["clone_groups"], 1)
        self.assertEqual(r["by_level"]["renamed"]["groups"], 1)
        self.assertEqual(r["by_level"]["exact"]["groups"], 0)

    def test_exact_clone_separate_from_renamed(self):
        r = scan_clones({"a.py": A, "b.py": A})
        self.assertEqual(r["by_level"]["exact"]["groups"], 1)
        self.assertEqual(r["groups"][0]["level"], "exact")

    def test_literal_difference_is_literal_level_only(self):
        r = scan_clones({"a.py": A, "c.py": C})
        self.assertEqual(r["clone_groups"], 1)
        self.assertEqual(r["by_level"]["literal"]["groups"], 1)
        self.assertEqual(r["by_level"]["renamed"]["groups"], 0)

    def test_docstring_ignored(self):
        r = scan_clones({"a.py": A,
                         "b.py": 'def g(q):\n    "doc"\n'
                                 + B.split("\n", 1)[1]})
        self.assertEqual(r["clone_groups"], 1)

    # --- scope: slice8 class names vs duplicate functions ---------------
    def test_seeded_duplicate_function_in_classes_caught(self):
        # slice8 guards duplicate class *names*; differently-named
        # classes with the same method body are invisible to it.
        src1 = "class Alpha:\n    " + A.replace("\n", "\n    ")
        src2 = "class Beta:\n    " + B.replace("\n", "\n    ")
        r = scan_clones({"nomorals/one/a.py": src1,
                         "nomorals/two/b.py": src2})
        self.assertEqual(r["clone_groups"], 1)
        self.assertEqual(r["class_bodies_not_scanned"], 2)
        self.assertEqual(
            {m["qualname"] for m in r["groups"][0]["members"]},
            {"Alpha.f", "Beta.g"})
        self.assertEqual(r["groups"][0]["relation"], "cross_dept")

    def test_within_file_and_within_dept_relations(self):
        r = scan_clones({"nomorals/one/a.py": A + B})
        self.assertEqual(r["by_relation"]["within_file"], 1)
        r = scan_clones({"nomorals/one/a.py": A, "nomorals/one/b.py": B})
        self.assertEqual(r["by_relation"]["within_dept"], 1)

    def test_async_sync_twin_named(self):
        r = scan_clones({"a.py": A, "b.py": ASYNC_B})
        self.assertEqual(r["clone_groups"], 1)
        self.assertTrue(r["groups"][0]["async_sync_twin"])
        self.assertEqual({m["kind"] for m in r["groups"][0]["members"]},
                         {"sync", "async"})

    # --- complexity floor: trivial excluded and counted -----------------
    def test_tiny_excluded_and_counted(self):
        r = scan_clones({"a.py": "def f():\n    return 1\n",
                         "b.py": "def g():\n    return 1\n"})
        self.assertEqual(r["verdict"], "no_clones")
        self.assertEqual(r["functions_seen"], 2)
        self.assertEqual(r["excluded_trivial"], 2)
        self.assertEqual(r["functions_eligible"], 0)

    def test_complexity_floor_excludes_straight_line_counted(self):
        straight = ("def f(x):\n    a = x + 1\n    b = a + 2\n"
                    "    c = b + 3\n    d = c + 4\n    return d + 5\n")
        straight2 = straight.replace("def f", "def g")
        r = scan_clones({"a.py": straight, "b.py": straight2},
                        min_complexity=2)
        self.assertEqual(r["verdict"], "no_clones")
        self.assertEqual(
            r["excluded_trivial_reasons"]["below_min_complexity"], 2)
        r = scan_clones({"a.py": straight, "b.py": straight2})
        self.assertEqual(r["clone_groups"], 1)

    # --- exclusions ------------------------------------------------------
    def test_exclusions_counted_unused_named(self):
        r = scan_clones({"a.py": A, "vendored/b.py": B},
                        exclusions=["vendored/", "nowhere/"])
        self.assertEqual(r["verdict"], "no_clones")
        self.assertEqual(r["excluded_functions"], 1)
        self.assertEqual(r["unused_exclusions"], ["nowhere/"])

    def test_exclusions_widening_refused_in_check(self):
        base = make_baseline(scan_clones({"a.py": A}), recorded_at=TODAY)
        scan = scan_clones({"a.py": A, "b.py": B}, exclusions=["b.py"])
        r = check_ratchet(scan, base, now=TODAY)
        self.assertEqual(r["verdict"], "exclusions_widened")
        self.assertFalse(r["ok"])

    def test_baseline_transition_refuses_widening(self):
        old = make_baseline(scan_clones({"a.py": A}), recorded_at=TODAY)
        widened = dict(old, exclusions=["b.py"])
        r = validate_baseline_transition(old, widened)
        self.assertEqual(r["verdict"], "baseline_widening_refused")
        blessed = make_baseline(scan_clones({"a.py": A, "b.py": B}),
                                recorded_at=TODAY)
        r = validate_baseline_transition(old, blessed)
        self.assertEqual(r["verdict"], "baseline_widening_refused")
        kinds = {x["kind"] for x in r["refusals"]}
        self.assertIn("new_clone_groups_blessed", kinds)
        self.assertTrue(validate_baseline_transition(old, old)["ok"])

    # --- ratchet identity: new pair / dept lines ------------------------
    def test_new_pair_regresses_even_if_total_falls(self):
        # Baseline: two literal-family groups (A/C and a second pair).
        # Structurally different second family (while-loop), so the
        # literal-level grouping does not merge it with A/C.
        e = ("def e(x):\n    total = 0\n    while x > 0:\n"
             "        total += x\n        x -= 1\n    return total\n")
        f2 = ("def w(n):\n    acc = 0\n    while n > 0:\n"
              "        acc += n\n        n -= 1\n    return acc\n")
        base_scan = scan_clones({"nomorals/one/a.py": A,
                                 "nomorals/one/c.py": C,
                                 "nomorals/one/e.py": e,
                                 "nomorals/one/f.py": f2})
        self.assertEqual(base_scan["clone_groups"], 2)
        base = make_baseline(base_scan, recorded_at=TODAY)
        # Now only ONE group, but it is a brand-new pair (A/B renamed):
        # total fell 2 -> 1, still a regression.
        scan = scan_clones({"nomorals/one/a.py": A, "nomorals/one/b.py": B})
        self.assertEqual(scan["clone_groups"], 1)
        r = check_ratchet(scan, base, now=TODAY)
        self.assertEqual(r["verdict"], "regressed")
        self.assertEqual(len(r["new_clone_groups"]), 1)

    def test_dept_cloned_lines_rise_regresses(self):
        base = make_baseline(
            scan_clones({"nomorals/one/a.py": A, "nomorals/one/b.py": B}),
            recorded_at=TODAY)
        # Same group hash, but a third copy lands in dept two.
        scan = scan_clones({"nomorals/one/a.py": A, "nomorals/one/b.py": B,
                            "nomorals/two/c.py": B.replace("g", "z")})
        r = check_ratchet(scan, base, now=TODAY)
        self.assertEqual(r["verdict"], "regressed")
        self.assertEqual(r["dept_cloned_line_rises"][0]["dept"], "two")

    def test_at_baseline_and_tighten(self):
        scan = scan_clones({"a.py": A, "b.py": B})
        base = make_baseline(scan, recorded_at=TODAY)
        self.assertTrue(check_ratchet(scan, base, now=TODAY)["ok"])
        clean = scan_clones({"a.py": A})
        self.assertEqual(check_ratchet(clean, base, now=TODAY)["verdict"],
                         "tighten_baseline")

    def test_stale_and_future_baseline_named(self):
        scan = scan_clones({"a.py": A, "b.py": B})
        old = make_baseline(scan, recorded_at="2026-01-01")
        r = check_ratchet(scan, old, now=TODAY, max_age_days=90)
        self.assertEqual(r["verdict"], "stale_baseline")
        self.assertFalse(r["ok"])
        future = make_baseline(scan, recorded_at="2027-01-01")
        self.assertEqual(
            check_ratchet(scan, future, now=TODAY)["verdict"],
            "stale_baseline")

    def test_cloned_lines_per_dept_reported(self):
        r = scan_clones({"nomorals/one/a.py": A, "nomorals/two/b.py": B})
        self.assertEqual(set(r["cloned_lines_by_dept"]), {"one", "two"})
        self.assertEqual(r["cloned_lines"],
                         sum(r["cloned_lines_by_dept"].values()))
        self.assertGreater(r["groups"][0]["redundant_lines"], 0)

    # --- legacy + garbage -------------------------------------------------
    def test_legacy_int_baseline_seed_fault(self):
        clean = scan_clones({"a.py": A})
        self.assertTrue(check_ratchet(clean, 0)["ok"])
        seeded = scan_clones({"a.py": A, "b.py": B})
        self.assertEqual(check_ratchet(seeded, 0)["verdict"], "regressed")
        self.assertEqual(check_ratchet(clean, 3)["verdict"],
                         "tighten_baseline")

    def test_garbage_refused(self):
        for bad in [{}, None, {"a.py": 1}]:
            self.assertEqual(scan_clones(bad)["verdict"], "bad_input")
        self.assertEqual(scan_clones({"a.py": A}, min_nodes=1)["verdict"],
                         "bad_input")
        self.assertEqual(
            scan_clones({"a.py": A}, exclusions=[""])["verdict"],
            "bad_input")
        self.assertEqual(check_ratchet({}, 0)["verdict"], "bad_input")
        self.assertEqual(
            check_ratchet(scan_clones({"a.py": A}), -1)["verdict"],
            "bad_input")
        self.assertEqual(
            check_ratchet(scan_clones({"a.py": A}),
                          {"group_hashes": "x"})["verdict"], "bad_input")
        self.assertEqual(make_baseline(scan_clones({"a.py": A}),
                                       recorded_at="soon")["verdict"],
                         "bad_input")

    def test_parse_error_named_unmeasurable(self):
        r = scan_clones({"a.py": A, "bad.py": "def ("})
        self.assertEqual(len(r["parse_errors"]), 1)
        self.assertEqual(check_ratchet(r, 0)["verdict"], "unmeasurable")
        self.assertEqual(make_baseline(r, recorded_at=TODAY)["verdict"],
                         "unmeasurable")


if __name__ == "__main__":
    unittest.main()
