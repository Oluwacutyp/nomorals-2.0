import unittest

from nomorals.agents.broad_suppress import (
    check_ratchet, make_baseline, scan_broad_suppress,
    validate_baseline_transition)

NOW = "2026-12-26T12:00:00+00:00"
HDR = "from contextlib import suppress\n"


def scan(src, path="nomorals/x.py", **kw):
    return scan_broad_suppress({path: src}, **kw)


class BroadSuppressTests(unittest.TestCase):
    def test_seeded_broad_red_specific_green(self):
        r = scan(HDR + "def f():\n    with suppress(Exception):\n        save()\n")
        self.assertEqual(r["verdict"], "broad_suppress_found")
        self.assertEqual(r["sites"][0]["kind"], "suppress_exception")
        self.assertEqual(r["sites"][0]["body_statements"], 1)
        r = scan(HDR + "def f():\n    with suppress(FileNotFoundError):\n        load()\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["denominator"]["specific_safe"], 1)

    def test_base_exception_and_process_control(self):
        r = scan(HDR + "with suppress(BaseException):\n    go()\n")
        self.assertEqual(r["sites"][0]["kind"], "suppress_base_exception")
        r = scan(HDR + "with suppress(KeyboardInterrupt):\n    go()\n")
        self.assertEqual(r["sites"][0]["kind"], "suppress_process_control")

    def test_broad_tuple_redundant(self):
        r = scan(HDR + "with suppress((ValueError, Exception)):\n    go()\n")
        self.assertEqual(r["sites"][0]["kind"], "suppress_broad_tuple")
        r = scan(HDR + "with suppress(ValueError, KeyError):\n    go()\n")
        self.assertEqual(r["verdict"], "clean")

    def test_suppress_nothing(self):
        r = scan(HDR + "with suppress():\n    go()\n")
        self.assertEqual(r["sites"][0]["kind"], "suppress_nothing")

    def test_module_and_alias_forms(self):
        r = scan("import contextlib\nwith contextlib.suppress(Exception):\n    go()\n")
        self.assertEqual(len(r["sites"]), 1)
        r = scan("import contextlib as cl\nwith cl.suppress(Exception):\n    go()\n")
        self.assertEqual(len(r["sites"]), 1)
        r = scan("from contextlib import suppress as hush\nwith hush(Exception):\n    go()\n")
        self.assertEqual(len(r["sites"]), 1)

    def test_created_not_with(self):
        r = scan(HDR + "ctx = suppress(Exception)\n")
        self.assertEqual(r["sites"][0]["context"], "created")

    def test_async_with_flagged(self):
        r = scan(HDR + "async def f():\n    async with suppress(ValueError):\n        go()\n")
        self.assertEqual(r["sites"][0]["kind"], "suppress_async_with")

    def test_custom_specific_and_unknown_type(self):
        r = scan(HDR + "with suppress(MyCustomError):\n    go()\n")
        self.assertEqual(r["verdict"], "clean")
        r = scan(HDR + "with suppress(some_var):\n    go()\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["counts"]["unknown_type"], 1)
        r = scan(HDR + "with suppress(*types):\n    go()\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_shadowed_and_unknown_receiver_origin(self):
        r = scan(HDR + "def f(suppress):\n    with suppress(Exception):\n        go()\n")
        self.assertEqual(r["counts"]["shadowed"], 1)
        self.assertEqual(r["sites"], [])
        r = scan("with thing.suppress(Exception):\n    go()\n")
        self.assertEqual(r["counts"]["unknown_receiver"], 1)
        self.assertEqual(r["verdict"], "unknown")
        r = scan("with suppress(Exception):\n    go()\n")
        self.assertEqual(r["counts"]["unknown_origin"], 1)
        self.assertEqual(r["verdict"], "unknown")

    def test_test_exemption_opt_in(self):
        src = HDR + "with suppress(Exception):\n    go()\n"
        r = scan(src, path="tests/test_x.py")
        self.assertEqual(r["test_exempt"], ["tests/test_x.py"])
        self.assertEqual(r["sites"], [])
        r = scan(src, path="tests/test_x.py", include_tests=True)
        self.assertEqual(len(r["sites"]), 1)

    def test_line_move_identity(self):
        a = scan(HDR + "def f():\n    with suppress(Exception):\n        go()\n")
        b = scan(HDR + "\n\n\ndef f():\n    with suppress(Exception):\n        go()\n")
        self.assertEqual(a["sites"][0]["id"], b["sites"][0]["id"])

    def test_garbage_empty_parse_no_sites(self):
        self.assertEqual(scan_broad_suppress("nope")["verdict"], "bad_input")
        self.assertEqual(scan_broad_suppress({})["verdict"], "no_sources")
        self.assertEqual(scan("def broken(:\n")["verdict"], "unknown")
        self.assertEqual(scan("x = 1\n")["verdict"], "no_suppress_sites")

    def test_exclusions_unused_all_excluded(self):
        src = HDR + "with suppress(Exception):\n    go()\n"
        r = scan(src, exclusions=["nomorals/x.py", "nomorals/y.py"])
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unused_exclusions"], ["nomorals/y.py"])

    def test_ratchet_falling_total_new_site(self):
        old = scan(HDR + "def a():\n    with suppress(Exception):\n        go()\n"
                         "def b():\n    with suppress(Exception):\n        go()\n")
        base = make_baseline(old, recorded_at=NOW)
        new = scan(HDR + "def a():\n    with suppress(Exception):\n        go()\n"
                         "def c():\n    with suppress(BaseException):\n        go()\n")
        r = check_ratchet(new, base, now=NOW)
        self.assertEqual(r["verdict"], "regression")
        self.assertEqual(len(r["new_sites"]), 1)
        same = check_ratchet(old, base, now=NOW)
        self.assertEqual(same["verdict"], "ok")

    def test_ratchet_stale_future_unknown_widening(self):
        s = scan(HDR + "with suppress(Exception):\n    go()\n")
        base = make_baseline(s, recorded_at="2020-01-01T00:00:00+00:00")
        self.assertIn("stale_baseline:too_old",
                      check_ratchet(s, base, now=NOW)["reasons"])
        base = make_baseline(s, recorded_at="2030-01-01T00:00:00+00:00")
        self.assertIn("stale_baseline:future",
                      check_ratchet(s, base, now=NOW)["reasons"])
        base = make_baseline(s, recorded_at=NOW)
        unk = scan("def broken(:\n")
        self.assertEqual(check_ratchet(unk, base, now=NOW)["verdict"],
                         "regression")
        widened = scan(HDR + "with suppress(Exception):\n    go()\n",
                       exclusions=["nomorals/z.py"])
        r = check_ratchet(widened, base, now=NOW)
        self.assertTrue(any(x.startswith("exclusion_widening")
                            for x in r["reasons"]))

    def test_transition_tighten_only(self):
        s = scan(HDR + "with suppress(Exception):\n    go()\n")
        base = make_baseline(s, recorded_at=NOW)
        empty = make_baseline(scan("x=1\n"), recorded_at=NOW)
        self.assertEqual(validate_baseline_transition(base, empty)["verdict"],
                         "ok")
        self.assertEqual(validate_baseline_transition(empty, base)["verdict"],
                         "regression")
        excl = dict(empty, exclusions=["nomorals/x.py"])
        self.assertEqual(validate_baseline_transition(empty, excl)["verdict"],
                         "regression")

    def test_denominator_named(self):
        r = scan(HDR + "with suppress(ValueError):\n    go()\n"
                       "with suppress(Exception):\n    go()\n")
        self.assertEqual(r["denominator"]["suppress_sites"], 2)
        self.assertEqual(r["denominator"]["flagged"], 1)


if __name__ == "__main__":
    unittest.main()
