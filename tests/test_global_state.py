from nomorals.agents.global_state import (
    scan_global_state, make_baseline, check_ratchet,
    validate_baseline_transition)

BAD = "_CACHE = {}\n\ndef put(k, v):\n    _CACHE[k] = v\n"
GOOD = ("from types import MappingProxyType\n"
        "TABLE = MappingProxyType({'a': 1})\n"
        "_LIMIT = 10\n\ndef get(k):\n    return TABLE.get(k)\n")

def test_seeded_mutated_global_red_immutable_green():
    scan = scan_global_state({"a.py": BAD})
    assert scan["verdict"] == "global_state_found"
    assert scan["sites"][0]["kind"] == "mutated_mutable_global"
    assert scan["sites"][0]["growth_mutations"] == 1
    assert scan["sites"][0]["mutated_in"] == ["put"]
    assert scan_global_state({"a.py": GOOD})["verdict"] == "clean"

def test_public_mutable_exposed_private_unmutated_counted():
    src = "REGISTRY = {}\n_PRIVATE = []\n"
    scan = scan_global_state({"a.py": src})
    assert [s["kind"] for s in scan["sites"]] == ["exposed_mutable_global"]
    assert scan["denominator"]["mutable_globals"] == 2

def test_global_rebinding_scalar():
    src = ("_CONFIGURED = False\n\ndef setup():\n"
           "    global _CONFIGURED\n    _CONFIGURED = True\n")
    scan = scan_global_state({"a.py": src})
    assert [s["kind"] for s in scan["sites"]] == ["global_rebinding"]
    assert scan["sites"][0]["rebound_in"] == ["setup"]

def test_local_shadow_not_flagged():
    src = ("_CACHE = {}\n\ndef f():\n    _CACHE = {}\n"
           "    _CACHE['k'] = 1\n    return _CACHE\n")
    scan = scan_global_state({"a.py": src})
    assert scan["verdict"] == "clean"
    assert scan["denominator"]["shadowed_mutations"] == 1

def test_parameter_shadow_and_closure_shadow():
    src = ("_ITEMS = []\n\ndef f(_ITEMS):\n    _ITEMS.append(1)\n"
           "def outer():\n    _ITEMS = []\n"
           "    def inner():\n        _ITEMS.append(2)\n    return inner\n")
    assert scan_global_state({"a.py": src})["verdict"] == "clean"

def test_method_mutation_and_removal_shapes():
    src = ("_LISTENERS = []\n\ndef start(x):\n    _LISTENERS.append(x)\n"
           "def stop():\n    _LISTENERS.clear()\n")
    site = scan_global_state({"a.py": src})["sites"][0]
    assert site["mutation_count"] == 2
    assert site["growth_mutations"] == 1
    assert site["removal_mutations"] == 1
    assert site["mutation_shapes"] == ["append", "clear"]

def test_init_mutations_counted_not_flagged():
    src = "_TABLE = {}\n_TABLE['a'] = 1\n\ndef get():\n    return _TABLE\n"
    scan = scan_global_state({"a.py": src})
    assert scan["verdict"] == "clean"
    assert scan["denominator"]["init_mutations"] == 1

def test_alias_to_mutable_and_unknown_construction():
    src = ("_CACHE = {}\n_ALIAS = _CACHE\n_STATE = build()\n"
           "def f():\n    _ALIAS['k'] = 1\n    _STATE.append(1)\n")
    kinds = sorted(s["kind"] for s in scan_global_state({"a.py": src})["sites"])
    assert kinds == ["mutated_mutable_global", "mutated_unknown_global"]

def test_aug_assign_only_under_global():
    src = ("_ITEMS = []\n\ndef f():\n    _ITEMS += [1]\n"
           "def g():\n    global _ITEMS\n    _ITEMS += [2]\n")
    site = scan_global_state({"a.py": src})["sites"][0]
    assert site["mutated_in"] == ["g"] and site["mutation_count"] == 1

def test_imported_mutation_residual_named():
    src = "from other import CACHE\n\ndef f():\n    CACHE['k'] = 1\n"
    scan = scan_global_state({"a.py": src})
    assert scan["verdict"] == "clean"
    assert scan["denominator"]["imported_mutations_residual"] == 1

def test_class_method_mutation_qualname_no_double_count():
    src = ("_CACHE = {}\n\nclass Svc:\n"
           "    def put(self, k, v):\n        _CACHE[k] = v\n")
    site = scan_global_state({"a.py": src})["sites"][0]
    assert site["mutated_in"] == ["Svc.put"]
    assert site["mutation_count"] == 1

def test_test_files_exempt_counted_opt_in():
    scan = scan_global_state({"tests/test_a.py": BAD, "a.py": GOOD})
    assert scan["verdict"] == "clean"
    assert scan["denominator"]["test_files_exempt"] == 1
    scan2 = scan_global_state({"tests/test_a.py": BAD},
                              include_test_files=True)
    assert scan2["verdict"] == "global_state_found"

def test_garbage_empty_parse_unknown():
    assert scan_global_state("nope")["verdict"] == "bad_input"
    assert scan_global_state({})["verdict"] == "no_sources"
    assert scan_global_state({"a.py": "def f(:\n"})["verdict"] == "unknown"
    assert scan_global_state({"a.py": BAD},
                             exclusions="a.py")["verdict"] == "bad_input"
    assert scan_global_state({"a.py": ""})["verdict"] == "unknown"

def test_exclusions_counted_unused_all_excluded_unknown():
    scan = scan_global_state({"a.py": BAD}, exclusions=("a.py", "zzz/"))
    assert scan["verdict"] == "unknown"
    assert scan["denominator"]["sources_excluded"] == 1
    assert scan["exclusions_unused"] == ["zzz/"]

def test_identity_stable_across_line_moves():
    a = scan_global_state({"a.py": BAD})["sites"][0]["id"]
    b = scan_global_state({"a.py": "\n\n\n" + BAD})["sites"][0]["id"]
    assert a == b == "a.py:_CACHE:mutated_mutable_global"

def test_ratchet_new_despite_falling_total():
    baseline = make_baseline(
        scan_global_state({"a.py": BAD, "b.py": BAD}),
        recorded_at="2026-12-26")
    now = scan_global_state({"a.py": GOOD, "b.py": GOOD, "c.py": BAD})
    result = check_ratchet(now, baseline, today="2026-12-26")
    assert result["verdict"] == "regression"
    assert result["new"] and len(result["resolved"]) == 2

def test_ratchet_worsened_stale_unknown():
    baseline = make_baseline(scan_global_state({"a.py": BAD}),
                             recorded_at="2026-01-01")
    bigger = BAD + "\ndef put2(k, v):\n    _CACHE[k] = v\n"
    result = check_ratchet(scan_global_state({"a.py": bigger}), baseline,
                           today="2026-12-26")
    kinds = [r["kind"] for r in result["regressions"]]
    assert "worsened_global_state" in kinds
    assert "stale_baseline" in kinds
    unknown = check_ratchet(scan_global_state({"a.py": "def f(:\n"}),
                            baseline, today="2026-12-26")
    assert unknown["verdict"] == "regression"

def test_transition_tighten_only():
    old = make_baseline(scan_global_state({"a.py": BAD}),
                        recorded_at="2026-12-26")
    blessed = make_baseline(scan_global_state({"a.py": BAD, "b.py": BAD}),
                            recorded_at="2026-12-26")
    assert validate_baseline_transition(old, blessed)["verdict"] == "refused"
    shrunk = make_baseline(scan_global_state({"a.py": GOOD}),
                           recorded_at="2026-12-26")
    assert validate_baseline_transition(old, shrunk)["verdict"] == "ok"
    widened = dict(shrunk, exclusions=["a.py"])
    assert validate_baseline_transition(old, widened)["verdict"] == "refused"

def test_denominator_named():
    scan = scan_global_state({"a.py": BAD})
    d = scan["denominator"]
    assert d["sources_scanned"] == 1 and d["sites_total"] == 1
    assert d["module_globals"] == 1 and d["mutable_globals"] == 1
    assert scan["counts"]["mutations_total"] == 1
