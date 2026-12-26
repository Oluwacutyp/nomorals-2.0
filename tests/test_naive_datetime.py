"""Workshop 16: naive-datetime ratchet seed faults."""
from nomorals.agents.naive_datetime import (
    check_ratchet, make_baseline, scan_naive_datetime,
    validate_baseline_transition)

NOW = 1_800_000_000.0


def scan(src, path="nomorals/x/mod.py", **kw):
    return scan_naive_datetime({path: src}, **kw)


def kinds(result):
    return sorted(s["kind"] for s in result["sites"])


def test_seeded_naive_now_red_aware_green():
    red = scan("from datetime import datetime\ndef f():\n    return datetime.now()\n")
    assert red["verdict"] == "naive_found" and kinds(red) == ["naive_now"]
    green = scan("from datetime import datetime, timezone\n"
                 "def f():\n    return datetime.now(timezone.utc)\n")
    assert green["verdict"] == "clean" and green["aware_counted"] == 1
    kw = scan("from datetime import datetime, timezone\n"
              "def f():\n    return datetime.now(tz=timezone.utc)\n")
    assert kw["verdict"] == "clean"


def test_tz_none_is_naive_not_aware():
    r = scan("from datetime import datetime\ndef f():\n    return datetime.now(tz=None)\n")
    assert kinds(r) == ["naive_now"] and r["aware_counted"] == 0


def test_today_utcnow_utcfromtimestamp():
    r = scan("from datetime import datetime\n"
             "a = datetime.today()\nb = datetime.utcnow()\n"
             "c = datetime.utcfromtimestamp(0)\n")
    assert kinds(r) == ["naive_today", "utcfromtimestamp", "utcnow"]


def test_fromtimestamp_positional_and_kwarg_tz():
    naive = scan("from datetime import datetime\nx = datetime.fromtimestamp(0)\n")
    assert kinds(naive) == ["naive_fromtimestamp"]
    aware = scan("from datetime import datetime, timezone\n"
                 "x = datetime.fromtimestamp(0, timezone.utc)\n"
                 "y = datetime.fromtimestamp(0, tz=timezone.utc)\n")
    assert aware["verdict"] == "clean" and aware["aware_counted"] == 2


def test_constructor_without_tzinfo():
    r = scan("from datetime import datetime, timezone\n"
             "a = datetime(2026, 1, 1)\n"
             "b = datetime(2026, 1, 1, tzinfo=timezone.utc)\n"
             "c = datetime(2026, 1, 1, tzinfo=None)\n")
    assert kinds(r) == ["naive_constructor", "naive_constructor"]
    assert r["aware_counted"] == 1


def test_strptime_format_zone():
    r = scan("from datetime import datetime\n"
             "a = datetime.strptime(s, '%Y-%m-%d')\n"
             "b = datetime.strptime(s, '%Y-%m-%d %z')\n")
    assert kinds(r) == ["naive_strptime"] and r["aware_counted"] == 1
    unknown = scan("from datetime import datetime\n"
                   "a = datetime.strptime(s, fmt)\n")
    assert unknown["verdict"] == "unknown" and unknown["unknown"]


def test_aliases_module_and_class():
    r = scan("import datetime as dt\nx = dt.datetime.now()\n")
    assert kinds(r) == ["naive_now"]
    r2 = scan("import datetime\nx = datetime.datetime.utcnow()\n")
    assert kinds(r2) == ["utcnow"]
    r3 = scan("from datetime import datetime as DT\nx = DT.today()\n")
    assert kinds(r3) == ["naive_today"]


def test_shadowed_root_skipped_and_counted():
    r = scan("from datetime import datetime\n"
             "def f(datetime):\n    return datetime.now()\n")
    assert r["sites"] == [] and r["shadowed_skips"] == 1


def test_unknown_receiver_never_guessed():
    r = scan("def f(clock):\n    return clock.now()\n")
    assert r["verdict"] == "clean" and r["sites"] == []


def test_kwargs_may_carry_tz_is_unknown_never_clean():
    r = scan("from datetime import datetime\n"
             "def f(**kw):\n    return datetime.now(**kw)\n")
    assert r["verdict"] == "unknown"
    assert r["unknown"][0]["reason"] == "naive_now_kwargs_may_carry_tz"


def test_garbage_empty_parse():
    assert scan_naive_datetime("nope")["verdict"] == "bad_input"
    assert scan_naive_datetime({})["verdict"] == "no_sources"
    assert scan_naive_datetime({"a.py": 3})["verdict"] == "bad_input"
    bad = scan("def broken(:\n")
    assert bad["verdict"] == "unknown" and bad["parse_errors"]


def test_exclusions_counted_unused_named_all_excluded_unknown():
    src = "from datetime import datetime\nx = datetime.now()\n"
    r = scan_naive_datetime({"nomorals/x/mod.py": src},
                            exclusions=["nomorals/x/*", "nomorals/y/*"])
    assert r["excluded_count"] == 1
    assert r["unused_exclusions"] == ["nomorals/y/*"]
    assert r["verdict"] == "unknown"  # nothing scanned, nothing proven


def test_ratchet_new_site_regresses_despite_falling_total():
    two = scan("from datetime import datetime\n"
               "def f():\n    return datetime.now()\n"
               "def g():\n    return datetime.today()\n")
    base = make_baseline(two, recorded_at=NOW)
    one_new = scan("from datetime import datetime\n"
                   "def h():\n    return datetime.utcnow()\n")
    verdict = check_ratchet(one_new, base, now=NOW + 60)
    assert verdict["verdict"] == "regression"
    assert verdict["new_sites"] and verdict["total"] < verdict["ceiling"]
    same = check_ratchet(two, base, now=NOW + 60)
    assert same["verdict"] == "ratchet_ok"


def test_ratchet_exclusion_widening_and_stale_baseline():
    one = scan("from datetime import datetime\nx = datetime.now()\n")
    base = make_baseline(one, recorded_at=NOW)
    widened = check_ratchet(one, base, exclusions=["nomorals/*"],
                            now=NOW + 60)
    assert "exclusions_widened" in widened["regressions"]
    stale = check_ratchet(one, base, now=NOW + 200 * 86400)
    assert stale["verdict"] == "unknown"
    assert "stale_baseline" in stale["problems"]
    future = make_baseline(one, recorded_at=NOW + 10_000)
    assert "baseline_from_the_future" in \
        check_ratchet(one, future, now=NOW)["problems"]


def test_transition_tighten_only():
    one = scan("from datetime import datetime\nx = datetime.now()\n")
    old = make_baseline(one, recorded_at=NOW)
    blessed = dict(old, sites=old["sites"] + ["nomorals/x/mod.py:g:utcnow#1"],
                   ceiling=old["ceiling"])
    assert validate_baseline_transition(old, blessed, now=NOW)["verdict"] \
        == "refused"
    raised = dict(old, ceiling=old["ceiling"] + 1)
    assert "raises_ceiling" in \
        validate_baseline_transition(old, raised, now=NOW)["refusals"]
    shrunk = dict(old, sites=[], ceiling=0)
    assert validate_baseline_transition(old, shrunk, now=NOW)["verdict"] \
        == "transition_ok"


def test_site_identity_stable_across_line_moves():
    a = scan("from datetime import datetime\ndef f():\n    return datetime.now()\n")
    b = scan("from datetime import datetime\n\n\ndef f():\n"
             "    x = 1\n    return datetime.now()\n")
    assert a["sites"][0]["site"] == b["sites"][0]["site"]
    assert a["sites"][0]["line"] != b["sites"][0]["line"]
