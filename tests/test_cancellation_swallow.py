import unittest

from nomorals.agents.cancellation_swallow import (
    check_ratchet,
    make_baseline,
    scan_cancellation_swallow,
    validate_baseline_transition,
)

NOW = "2026-12-26T12:00:00+00:00"
HDR = "import asyncio\n"


def scan(src, path="nomorals/x.py", **kw):
    return scan_cancellation_swallow({path: src}, **kw)


def handler(body, exc="asyncio.CancelledError"):
    return (HDR + "async def f():\n    try:\n        await go()\n"
            f"    except {exc}:\n{body}")


class CancellationSwallowTests(unittest.TestCase):
    def test_seeded_swallow_red_reraise_green(self):
        r = scan(handler("        return None\n"))
        self.assertEqual(r["verdict"], "cancellation_swallow_found")
        self.assertEqual(r["sites"][0]["kind"], "cancelled_swallowed")
        self.assertEqual(r["sites"][0]["detail"], "return")
        r = scan(handler("        cleanup()\n        raise\n"))
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["denominator"]["reraise_safe"], 1)

    def test_pass_break_continue_fallthrough(self):
        for body, detail in [("        pass\n", "pass"),
                             ("        log()\n", "fallthrough")]:
            r = scan(handler(body))
            self.assertEqual(r["sites"][0]["detail"], detail)
        src = (HDR + "async def f():\n    while True:\n        try:\n"
               "            await go()\n        except asyncio.CancelledError:\n"
               "            break\n")
        self.assertEqual(scan(src)["sites"][0]["detail"], "break")
        src = src.replace("break", "continue")
        self.assertEqual(scan(src)["sites"][0]["detail"], "continue")

    def test_builtin_and_from_import_alias(self):
        r = scan(handler("        return 1\n", exc="CancelledError"))
        self.assertEqual(len(r["sites"]), 1)
        src = ("from asyncio import CancelledError as CE\n"
               "async def f():\n    try:\n        await go()\n"
               "    except CE:\n        return 1\n")
        self.assertEqual(len(scan(src)["sites"]), 1)
        src = ("import asyncio as aio\nasync def f():\n    try:\n"
               "        await go()\n    except aio.CancelledError:\n"
               "        return 1\n")
        self.assertEqual(len(scan(src)["sites"]), 1)

    def test_tuple_handler_with_cancel(self):
        r = scan(handler("        return 1\n",
                         exc="(ValueError, asyncio.CancelledError)"))
        self.assertEqual(len(r["sites"]), 1)
        self.assertIn("CancelledError", r["sites"][0]["handler"])

    def test_converted_cancellation(self):
        r = scan(handler("        raise RuntimeError('stopped')\n"))
        self.assertEqual(r["sites"][0]["kind"], "cancelled_converted")
        self.assertEqual(r["sites"][0]["detail"], "converted:RuntimeError")

    def test_reraise_new_cancelled_and_bound(self):
        r = scan(handler("        raise asyncio.CancelledError()\n"))
        self.assertEqual(r["verdict"], "clean")
        src = (HDR + "async def f():\n    try:\n        await go()\n"
               "    except asyncio.CancelledError as e:\n        raise e\n")
        self.assertEqual(scan(src)["verdict"], "clean")

    def test_conditional_reraise(self):
        r = scan(handler("        if retry:\n            raise\n"))
        self.assertEqual(r["sites"][0]["kind"],
                         "cancelled_conditional_reraise")
        r = scan(handler("        if done:\n            return 1\n"
                         "        raise\n"))
        self.assertEqual(r["sites"][0]["detail"], "exit_before_reraise")

    def test_suppress_cancelled(self):
        src = ("import asyncio\nfrom contextlib import suppress\n"
               "async def f():\n    with suppress(asyncio.CancelledError):\n"
               "        await go()\n")
        r = scan(src)
        self.assertEqual(r["sites"][0]["kind"], "suppress_cancelled")
        src = ("import contextlib\nasync def f():\n"
               "    with contextlib.suppress(CancelledError, ValueError):\n"
               "        await go()\n")
        self.assertEqual(len(scan(src)["sites"]), 1)
        src = ("from contextlib import suppress\nasync def f():\n"
               "    with suppress(ValueError):\n        await go()\n")
        self.assertEqual(scan(src)["verdict"], "no_cancellation_sites")

    def test_broad_and_non_cancel_classified(self):
        r = scan(handler("        return 1\n", exc="Exception"))
        self.assertEqual(r["sites"], [])
        self.assertEqual(r["counts"]["broad_classified"], 1)
        r = scan(handler("        return 1\n", exc="ValueError"))
        self.assertEqual(r["counts"]["non_cancel_handlers"], 1)
        r = scan(HDR + "async def f():\n    try:\n        await go()\n"
                 "    except:\n        return 1\n")
        self.assertEqual(r["counts"]["broad_classified"], 1)

    def test_unknown_origin_receiver_shadowed(self):
        src = ("from mylib import CancelledError\nasync def f():\n"
               "    try:\n        await go()\n    except CancelledError:\n"
               "        return 1\n")
        r = scan(src)
        self.assertEqual(r["sites"], [])
        self.assertEqual(r["verdict"], "unknown")
        r = scan(handler("        return 1\n", exc="thing.CancelledError"))
        self.assertEqual(r["counts"]["unknown_receiver"], 1)
        self.assertEqual(r["verdict"], "unknown")
        src = ("async def f(CancelledError):\n    try:\n        await go()\n"
               "    except CancelledError:\n        return 1\n")
        r = scan(src)
        self.assertEqual(r["sites"], [])
        self.assertEqual(r["counts"]["shadowed"], 1)

    def test_nested_raise_not_credited(self):
        body = ("        def inner():\n            raise\n"
                "        return 1\n")
        r = scan(handler(body))
        self.assertEqual(r["sites"][0]["kind"], "cancelled_swallowed")

    def test_test_exemption_opt_in(self):
        src = handler("        return 1\n")
        r = scan(src, path="tests/test_x.py")
        self.assertEqual(r["test_exempt"], ["tests/test_x.py"])
        r = scan(src, path="tests/test_x.py", include_tests=True)
        self.assertEqual(len(r["sites"]), 1)

    def test_line_move_identity(self):
        a = scan(handler("        return 1\n"))["sites"][0]["id"]
        b = scan("\n\n\n" + handler("        return 1\n"))["sites"][0]["id"]
        self.assertEqual(a, b)

    def test_garbage_empty_parse_no_sites(self):
        self.assertEqual(scan_cancellation_swallow([])["verdict"],
                         "bad_input")
        self.assertEqual(scan_cancellation_swallow({})["verdict"],
                         "no_sources")
        self.assertEqual(scan("def broken(:\n")["verdict"], "unknown")
        self.assertEqual(scan("x = 1\n")["verdict"],
                         "no_cancellation_sites")

    def test_exclusions_unused_all_excluded(self):
        src = handler("        return 1\n")
        r = scan(src, exclusions=["nomorals/other.py"])
        self.assertEqual(r["unused_exclusions"], ["nomorals/other.py"])
        r = scan(src, exclusions=["nomorals/*.py"])
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["excluded"], ["nomorals/x.py"])

    def test_ratchet_falling_total_regression(self):
        two = scan(handler("        return 1\n") +
                   "async def g():\n    try:\n        await go()\n"
                   "    except asyncio.CancelledError:\n        pass\n")
        base = make_baseline(two, recorded_at=NOW)
        one_new = scan(handler("        return 1\n", exc="CancelledError")
                       .replace("async def f", "async def h"))
        r = check_ratchet(one_new, base, now=NOW)
        self.assertEqual(r["verdict"], "regression")
        self.assertTrue(r["new_sites"])

    def test_ratchet_stale_future_unknown_widening(self):
        src = handler("        return 1\n")
        base = make_baseline(scan(src), recorded_at=NOW)
        r = check_ratchet(scan(src), base,
                          now="2027-12-26T12:00:00+00:00")
        self.assertIn("stale_baseline:too_old", r["reasons"])
        r = check_ratchet(scan(src), base,
                          now="2026-12-25T12:00:00+00:00")
        self.assertIn("stale_baseline:future", r["reasons"])
        r = check_ratchet(scan("def broken(:\n"), base, now=NOW)
        self.assertTrue(any(x.startswith("unknown_scan")
                            for x in r["reasons"]))
        r = check_ratchet(scan(src, exclusions=["nomorals/y.py"]), base,
                          now=NOW)
        self.assertTrue(any(x.startswith("exclusion_widening")
                            for x in r["reasons"]))

    def test_transition_blessing_refused(self):
        base = make_baseline(scan(handler("        raise\n")),
                             recorded_at=NOW)
        new = make_baseline(scan(handler("        return 1\n")),
                            recorded_at=NOW)
        r = validate_baseline_transition(base, new)
        self.assertEqual(r["verdict"], "regression")
        r = validate_baseline_transition(base, base)
        self.assertEqual(r["verdict"], "ok")


if __name__ == "__main__":
    unittest.main()
