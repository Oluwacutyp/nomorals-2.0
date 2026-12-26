import unittest

from nomorals.agents.generator_contract import check_ratchet, scan


def kinds(src, **kw):
    r = scan({"m.py": src}, **kw)
    return r, [f["kind"] for f in r["findings"]]


class GeneratorContractTests(unittest.TestCase):
    def test_plain_generator_clean(self):
        r, k = kinds("def g():\n yield 1\n")
        self.assertEqual((r["verdict"], k, r["safe"]["plain_generator"]),
                         ("clean", [], 1))

    def test_async_generator_clean(self):
        r, k = kinds("async def g():\n yield 1\n")
        self.assertEqual((r["verdict"], r["safe"]["async_generator"]),
                         ("clean", 1))

    def test_raise_stopiteration(self):
        _, k = kinds("def g():\n yield 1\n raise StopIteration\n")
        self.assertEqual(k, ["stopiteration_in_generator"])

    def test_raise_stopiteration_call(self):
        _, k = kinds("def g():\n yield 1\n raise StopIteration('x')\n")
        self.assertEqual(k, ["stopiteration_in_generator"])

    def test_raise_stop_subclass(self):
        _, k = kinds("class MyStop(StopIteration):\n pass\n"
                     "def g():\n yield 1\n raise MyStop\n")
        self.assertEqual(k, ["stopiteration_in_generator"])

    def test_raise_stopasync_in_async(self):
        _, k = kinds("async def g():\n yield 1\n"
                     " raise StopAsyncIteration\n")
        self.assertEqual(k, ["stopasynciteration_in_generator"])

    def test_raise_wrong_stop_not_judged(self):
        r, k = kinds("def g():\n yield 1\n raise StopAsyncIteration\n")
        self.assertEqual((r["verdict"], k), ("clean", []))

    def test_raise_stop_in_plain_function_not_judged(self):
        r, k = kinds("def h():\n raise StopIteration\n")
        self.assertEqual((r["verdict"], r["sites"]), ("no_sites", 0))

    def test_raise_stop_in_nested_plain_not_judged(self):
        r, k = kinds("def g():\n def h():\n  raise StopIteration\n"
                     " yield 1\n")
        self.assertEqual((r["verdict"], k), ("clean", []))

    def test_bare_raise_in_except_stop(self):
        _, k = kinds("def g():\n try:\n  yield 1\n"
                     " except StopIteration:\n  raise\n")
        self.assertEqual(k, ["stopiteration_in_generator"])

    def test_bare_raise_inner_handler_rebinds(self):
        r, k = kinds("def g():\n try:\n  yield 1\n"
                     " except StopIteration:\n  try:\n   pass\n"
                     "  except ValueError:\n   raise\n")
        self.assertEqual((r["verdict"], k), ("clean", []))

    def test_bare_raise_except_tuple(self):
        _, k = kinds("def g():\n try:\n  yield 1\n"
                     " except (ValueError, StopIteration):\n  raise\n")
        self.assertEqual(k, ["stopiteration_in_generator"])

    def test_shadowed_stop_unknown(self):
        r, k = kinds("StopIteration = ValueError\n"
                     "def g():\n yield 1\n raise StopIteration\n")
        self.assertEqual((r["verdict"], k), ("unknown", []))
        self.assertGreaterEqual(r["unknown"], 1)

    def test_import_alias_stop(self):
        _, k = kinds("from builtins import StopIteration as SI\n"
                     "def g():\n yield 1\n raise SI\n")
        self.assertEqual(k, ["stopiteration_in_generator"])

    def test_yield_from_non_iterable(self):
        for lit in ("1", "None", "True", "1.5"):
            _, k = kinds(f"def g():\n yield from {lit}\n")
            self.assertEqual(k, ["yield_from_non_iterable"], lit)

    def test_yield_from_iterable_literal_safe(self):
        for lit in ("[1]", "(1,)", "'ab'", "{1: 2}", "{1}"):
            r, k = kinds(f"def g():\n yield from {lit}\n")
            self.assertEqual((r["verdict"], k), ("clean", []), lit)
            self.assertEqual(r["safe"]["yield_from_iterable"], 1)

    def test_yield_from_sync_generator_safe(self):
        r, k = kinds("def h():\n yield 1\ndef g():\n yield from h()\n")
        self.assertEqual((r["verdict"], k), ("clean", []))

    def test_yield_from_async_generator(self):
        _, k = kinds("async def h():\n yield 1\n"
                     "def g():\n yield from h()\n")
        self.assertEqual(k, ["yield_from_async_generator"])

    def test_yield_from_dynamic_not_judged(self):
        r, k = kinds("def g(xs):\n yield from xs\n")
        self.assertEqual((r["verdict"], k), ("clean", []))

    def test_generator_dunder_init(self):
        _, k = kinds("class A:\n def __init__(self):\n  yield 1\n")
        self.assertEqual(k, ["generator_dunder"])

    def test_generator_dunder_str_next_eq(self):
        for name in ("__str__", "__next__", "__eq__", "__len__",
                     "__bool__", "__new__"):
            _, k = kinds(f"class A:\n def {name}(self):\n  yield 1\n")
            self.assertEqual(k, ["generator_dunder"], name)

    def test_async_generator_anext_dunder(self):
        _, k = kinds("class A:\n async def __anext__(self):\n  yield 1\n")
        self.assertEqual(k, ["generator_dunder"])

    def test_iter_dunder_safe(self):
        r, k = kinds("class A:\n def __iter__(self):\n  yield 1\n")
        self.assertEqual((r["verdict"], r["safe"]["iter_dunder_generator"]),
                         ("clean", 1))

    def test_aiter_dunder_safe(self):
        r, k = kinds("class A:\n async def __aiter__(self):\n  yield 1\n")
        self.assertEqual((r["verdict"], r["safe"]["iter_dunder_generator"]),
                         ("clean", 1))

    def test_property_generator_not_dunder(self):
        r, k = kinds("class A:\n @property\n def x(self):\n  yield 1\n")
        self.assertEqual((r["verdict"], k), ("clean", []))

    def test_send_before_start(self):
        _, k = kinds("def g():\n yield 1\ng().send(5)\n")
        self.assertEqual(k, ["send_before_start"])

    def test_send_none_safe(self):
        r, k = kinds("def g():\n yield 1\ng().send(None)\n")
        self.assertEqual((r["verdict"], r["safe"]["send_none_first"]),
                         ("clean", 1))

    def test_send_dynamic_unknown(self):
        r, k = kinds("def g():\n yield 1\ng().send(x)\n")
        self.assertEqual((r["verdict"], k), ("unknown", []))

    def test_send_foreign_not_judged(self):
        r, k = kinds("other().send(5)\n")
        self.assertEqual((r["verdict"], r["sites"]), ("no_sites", 0))

    def test_for_over_async(self):
        _, k = kinds("async def g():\n yield 1\nfor x in g():\n pass\n")
        self.assertEqual(k, ["iteration_mismatch"])

    def test_async_for_over_sync(self):
        _, k = kinds("def g():\n yield 1\n"
                     "async def main():\n async for x in g():\n  pass\n")
        self.assertEqual(k, ["iteration_mismatch"])

    def test_iteration_match_safe(self):
        r, k = kinds("def g():\n yield 1\nfor x in g():\n pass\n")
        self.assertEqual((r["verdict"], r["safe"]["iteration_match"]),
                         ("clean", 1))

    def test_decorated_generator_unknown(self):
        r, k = kinds("@mystery\ndef g():\n yield 1\n"
                     " raise StopIteration\n")
        self.assertEqual((r["verdict"], k), ("unknown", []))

    def test_conditional_generator_unknown(self):
        r, k = kinds("if True:\n def g():\n  yield 1\n"
                     "  raise StopIteration\n")
        self.assertEqual((r["verdict"], k), ("unknown", []))

    def test_ambiguous_generator_unknown(self):
        r, k = kinds("def g():\n yield 1\ndef g():\n yield 2\n"
                     "g().send(5)\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_no_sites_never_clean(self):
        r = scan({"m.py": "x = 1\n"})
        self.assertEqual(r["verdict"], "no_sites")

    def test_parse_error_unknown(self):
        r = scan({"m.py": "def g(:\n"})
        self.assertEqual(r["verdict"], "unknown")

    def test_bad_input(self):
        self.assertEqual(scan("nope")["verdict"], "bad_input")
        self.assertEqual(scan({"m.py": 1})["verdict"], "bad_input")

    def test_no_sources(self):
        self.assertEqual(scan({})["verdict"], "no_sources")

    def test_test_path_exempt_counted(self):
        r = scan({"tests/test_x.py": "def g():\n yield 1\n"
                                     " raise StopIteration\n"})
        self.assertEqual((r["exempted"], r["findings"]), (1, []))
        r2 = scan({"tests/test_x.py": "def g():\n yield 1\n"
                                      " raise StopIteration\n"},
                  include_tests=True)
        self.assertEqual(len(r2["findings"]), 1)

    def test_identity_line_move_stable(self):
        a = scan({"m.py": "def g():\n yield 1\n raise StopIteration\n"})
        b = scan({"m.py": "\n\ndef g():\n yield 1\n raise StopIteration\n"})
        self.assertEqual(a["findings"][0]["id"], b["findings"][0]["id"])

    def test_duplicate_findings_distinct(self):
        r, k = kinds("def g():\n yield 1\n raise StopIteration\n"
                     " raise StopIteration\n")
        self.assertEqual(len(k), 2)
        self.assertNotEqual(r["findings"][0]["id"], r["findings"][1]["id"])

    def test_exclusions_counted_unused_named(self):
        src = "def g():\n yield 1\n raise StopIteration\n"
        fid = scan({"m.py": src})["findings"][0]["id"]
        r = scan({"m.py": src}, exclusions=(fid, "deadbeefdeadbeef"))
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["exclusions_used"], [fid])
        self.assertEqual(r["exclusions_unused"], ["deadbeefdeadbeef"])

    def test_ratchet_ok_and_regression(self):
        src = "def g():\n yield 1\n raise StopIteration\n"
        r = scan({"m.py": src})
        fid = r["findings"][0]["id"]
        self.assertTrue(check_ratchet([fid], r)["passed"])
        bad = check_ratchet([], r)
        self.assertEqual((bad["verdict"], bad["passed"]),
                         ("regression", False))

    def test_ratchet_falling_total_still_regression(self):
        src = ("def g():\n yield 1\n raise StopIteration\n"
               "def h():\n yield from 1\n")
        r = scan({"m.py": src})
        ids = [f["id"] for f in r["findings"]]
        # Baseline larger but missing a current id: still regression.
        bad = check_ratchet(ids[1:] + ["a" * 16, "b" * 16], r)
        self.assertEqual(bad["verdict"], "regression")
        self.assertGreater(bad["baseline_total"], bad["current_total"])

    def test_ratchet_unknown_scan_cannot_pass(self):
        r = scan({"m.py": "x = 1\n"})
        self.assertFalse(check_ratchet([], r)["passed"])

    def test_denominator_sites(self):
        r, _ = kinds("def g():\n yield 1\nasync def h():\n yield 2\n"
                     "for x in g():\n pass\n")
        self.assertEqual(r["sites"], 3)


if __name__ == "__main__":
    unittest.main()
