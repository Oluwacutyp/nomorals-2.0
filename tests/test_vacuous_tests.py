from nomorals.agents.vacuous_tests import (
    check_ratchet, make_baseline, scan_vacuous_tests,
    validate_baseline_transition)

GOOD = "def test_add():\n    assert 1 + 1 == 2\n"
VAC = "def test_nothing():\n    x = compute()\n    print(x)\n"

def test_seeded_vacuous_red_assert_green():
    r = scan_vacuous_tests({"tests/test_a.py": GOOD + VAC})
    assert r["verdict"] == "vacuous_found" and r["tests_scanned"] == 2
    assert [v["qualname"] for v in r["vacuous"]] == ["test_nothing"]
    assert scan_vacuous_tests({"t.py": GOOD})["verdict"] == "clean"

def test_empty_and_docstring_only():
    src = "def test_a():\n    pass\ndef test_b():\n    'later'\n    ...\n"
    r = scan_vacuous_tests({"t.py": src})
    assert [v["reason"] for v in r["vacuous"]] == ["empty_body", "empty_body"]

def test_raises_and_unittest_and_mock_evidence():
    src = ("import pytest\n"
           "def test_r():\n    with pytest.raises(ValueError):\n        f()\n"
           "class TestThing:\n"
           "    def test_u(self):\n        self.assertEqual(1, 1)\n"
           "    def test_m(self):\n        mock.assert_called_once()\n")
    r = scan_vacuous_tests({"t.py": src})
    assert r["verdict"] == "clean" and r["tests_scanned"] == 3

def test_helper_asserted_named():
    src = ("def check(x):\n    assert x > 0\n"
           "def test_h():\n    check(compute())\n")
    r = scan_vacuous_tests({"t.py": src})
    assert r["verdict"] == "clean"
    assert r["evidence_counts"]["helper_asserted"] == 1

def test_swallowed_assertion_is_vacuous():
    src = ("def test_s():\n    try:\n        assert compute() == 1\n"
           "    except AssertionError:\n        pass\n")
    r = scan_vacuous_tests({"t.py": src})
    assert r["vacuous"][0]["reason"] == "assertion_swallowed"

def test_nested_def_assert_not_evidence():
    src = ("def test_n():\n    def inner():\n        assert True\n"
           "    print(inner)\n")
    r = scan_vacuous_tests({"t.py": src})
    assert r["verdict"] == "vacuous_found"

def test_async_test_scanned():
    src = "async def test_a():\n    await run()\n"
    assert scan_vacuous_tests({"t.py": src})["vacuous_count"] == 1

def test_garbage_empty_parse_never_clean():
    assert scan_vacuous_tests("nope")["verdict"] == "bad_input"
    assert scan_vacuous_tests({})["verdict"] == "no_sources"
    assert scan_vacuous_tests({"t.py": "x = 1\n"})["verdict"] == "no_tests"
    r = scan_vacuous_tests({"t.py": "def test_x(:\n"})
    assert r["verdict"] == "unknown" and r["unknown_files"]

def test_exclusions_counted_unused_named():
    r = scan_vacuous_tests({"tests/test_a.py": VAC, "tests/test_b.py": GOOD},
                           exclusions=["tests/test_a.py", "tests/nope.py"])
    assert r["verdict"] == "clean" and r["excluded_files"] == 1
    assert r["unused_exclusions"] == ["tests/nope.py"]

def test_ratchet_new_vacuous_regresses_despite_falling_total():
    base_scan = scan_vacuous_tests({"t.py": VAC + VAC.replace("nothing", "old2")})
    base = make_baseline(base_scan, "2026-12-01")
    now = scan_vacuous_tests({"t.py": VAC.replace("nothing", "brand_new")})
    r = check_ratchet(now, base, "2026-12-26")
    assert r["verdict"] == "regression" and r["new_vacuous"]
    ok = check_ratchet(scan_vacuous_tests({"t.py": GOOD}), base, "2026-12-26")
    assert ok["verdict"] == "ok" and len(ok["fixed"]) == 2

def test_stale_and_future_baseline_named():
    base = make_baseline(scan_vacuous_tests({"t.py": GOOD}), "2026-01-01")
    assert check_ratchet(scan_vacuous_tests({"t.py": GOOD}), base,
                         "2026-12-26")["verdict"] == "stale_baseline"
    base2 = make_baseline(scan_vacuous_tests({"t.py": GOOD}), "2027-01-01")
    assert check_ratchet(scan_vacuous_tests({"t.py": GOOD}), base2,
                         "2026-12-26")["verdict"] == "stale_baseline"

def test_transition_tighten_only():
    old = make_baseline(scan_vacuous_tests({"t.py": VAC}), "2026-12-01")
    blessed = dict(old, vacuous_ids=old["vacuous_ids"] + ["t.py::test_new"])
    assert validate_baseline_transition(old, blessed)["verdict"] == "refused"
    widened = dict(old, exclusions=["tests/"])
    assert validate_baseline_transition(old, widened)["verdict"] == "refused"
    shrunk = dict(old, vacuous_ids=[])
    assert validate_baseline_transition(old, shrunk)["verdict"] == "ok"

def test_denominator_named():
    r = scan_vacuous_tests({"t.py": GOOD + VAC})
    assert "2 test functions scanned" in r["denominator"]
