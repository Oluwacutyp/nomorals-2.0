from nomorals.agents.unreachable_code import (
    scan_unreachable, make_baseline, check_ratchet,
    validate_baseline_transition)

DEAD = "def f():\n    return 1\n    x = 2\n    print(x)\n"
LIVE = "def f():\n    x = 2\n    return x\n"

def test_seeded_dead_red_live_green():
    assert scan_unreachable({"a.py": DEAD})["verdict"] == "unreachable_found"
    assert scan_unreachable({"a.py": LIVE})["verdict"] == "clean"

def test_after_raise_break_continue():
    src = ("def f():\n    raise ValueError\n    x = 1\n"
           "def g():\n    for i in y:\n        break\n        z = 1\n"
           "        continue\n        w = 2\n")
    kinds = [s["kind"] for s in scan_unreachable({"a.py": src})["sites"]]
    assert kinds == ["after_raise", "after_break"]

def test_both_branches_terminate():
    src = "def f(c):\n    if c:\n        return 1\n    else:\n        return 2\n    x = 3\n"
    sites = scan_unreachable({"a.py": src})["sites"]
    assert [s["kind"] for s in sites] == ["after_both_branches_terminate"]

def test_one_branch_live_not_flagged():
    src = "def f(c):\n    if c:\n        return 1\n    x = 3\n    return x\n"
    assert scan_unreachable({"a.py": src})["verdict"] == "clean"

def test_constant_branches():
    src = ("def f():\n    if False:\n        x = 1\n    if True:\n        y = 2\n"
           "    else:\n        y = 3\n    while 0:\n        z = 4\n    return y\n")
    kinds = sorted(s["kind"] for s in scan_unreachable({"a.py": src})["sites"])
    assert kinds == ["constant_false_branch", "constant_false_loop",
                     "constant_true_else"]

def test_nonconstant_condition_never_guessed():
    src = "def f(DEBUG):\n    if DEBUG:\n        x = 1\n    return 2\n"
    assert scan_unreachable({"a.py": src})["verdict"] == "clean"

def test_nested_scope_own_qualname():
    src = ("def outer():\n    def inner():\n        return 1\n        x = 2\n"
           "    return inner\n")
    sites = scan_unreachable({"a.py": src})["sites"]
    assert sites[0]["qualname"] == "outer.inner"

def test_try_finally_terminates():
    src = ("def f():\n    try:\n        x = 1\n    finally:\n        return 2\n"
           "    y = 3\n")
    assert scan_unreachable({"a.py": src})["sites"]

def test_test_files_exempt_counted_opt_in():
    scan = scan_unreachable({"tests/test_a.py": DEAD, "a.py": LIVE})
    assert scan["verdict"] == "clean"
    assert scan["denominator"]["test_files_exempt"] == 1
    scan2 = scan_unreachable({"tests/test_a.py": DEAD},
                             include_test_files=True)
    assert scan2["verdict"] == "unreachable_found"

def test_garbage_empty_parse_unknown():
    assert scan_unreachable("nope")["verdict"] == "bad_input"
    assert scan_unreachable({})["verdict"] == "no_sources"
    assert scan_unreachable({"a.py": "def f(:\n"})["verdict"] == "unknown"
    assert scan_unreachable({"a.py": DEAD}, exclusions="a.py")["verdict"] == "bad_input"

def test_exclusions_counted_unused_all_excluded_unknown():
    scan = scan_unreachable({"a.py": DEAD}, exclusions=("a.py", "zzz/"))
    assert scan["verdict"] == "unknown"
    assert scan["denominator"]["sources_excluded"] == 1
    assert scan["exclusions_unused"] == ["zzz/"]

def test_identity_stable_across_line_moves():
    moved = "\n\n\n" + DEAD
    a = scan_unreachable({"a.py": DEAD})["sites"][0]["id"]
    b = scan_unreachable({"a.py": moved})["sites"][0]["id"]
    assert a == b

def test_ratchet_new_despite_falling_total():
    base_scan = scan_unreachable({"a.py": DEAD, "b.py": DEAD})
    baseline = make_baseline(base_scan, recorded_at="2026-12-26")
    now = scan_unreachable({"a.py": LIVE, "b.py": LIVE, "c.py": DEAD})
    result = check_ratchet(now, baseline, today="2026-12-26")
    assert result["verdict"] == "regression"
    assert result["new"] and len(result["resolved"]) == 2

def test_ratchet_worsened_and_stale_and_unknown():
    baseline = make_baseline(scan_unreachable({"a.py": DEAD}),
                             recorded_at="2026-01-01")
    bigger = "def f():\n    return 1\n    x = 2\n    y = 3\n    z = 4\n"
    result = check_ratchet(scan_unreachable({"a.py": bigger}), baseline,
                           today="2026-12-26")
    kinds = [r["kind"] for r in result["regressions"]]
    assert "worsened_unreachable" in kinds and "stale_baseline" in kinds
    unknown = check_ratchet(scan_unreachable({"a.py": "def f(:\n"}),
                            baseline, today="2026-12-26")
    assert unknown["verdict"] == "regression"

def test_transition_tighten_only():
    old = make_baseline(scan_unreachable({"a.py": DEAD}),
                        recorded_at="2026-12-26")
    blessed = make_baseline(scan_unreachable({"a.py": DEAD, "b.py": DEAD}),
                            recorded_at="2026-12-26")
    assert validate_baseline_transition(old, blessed)["verdict"] == "refused"
    shrunk = make_baseline(scan_unreachable({"a.py": LIVE}),
                           recorded_at="2026-12-26")
    assert validate_baseline_transition(old, shrunk)["verdict"] == "ok"
    widened = dict(shrunk, exclusions=["a.py"])
    assert validate_baseline_transition(old, widened)["verdict"] == "refused"

def test_denominator_named():
    scan = scan_unreachable({"a.py": DEAD})
    d = scan["denominator"]
    assert d["sources_scanned"] == 1 and d["sites_total"] == 1
    assert scan["counts"]["unreachable_statements"] == 2
