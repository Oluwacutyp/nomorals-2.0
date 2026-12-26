import unittest

from nomorals.agents.exception_group_contract import check_ratchet, scan


def kinds(src, **kw):
    r = scan({"a.py": src}, **kw)
    return r, [f["kind"] for f in r["findings"]]


class ExceptionGroupContractTest(unittest.TestCase):
    def test_plain_clean(self):
        r, k = kinds("eg = ExceptionGroup('x', [ValueError()])\n")
        self.assertEqual((r["verdict"], k, r["sites"]), ("clean", [], 1))
        self.assertEqual(r["safe"]["construction"], 1)

    def test_base_group_clean(self):
        r, k = kinds(
            "eg = BaseExceptionGroup('x', [KeyboardInterrupt(),"
            " ValueError()])\n")
        self.assertEqual((r["verdict"], k), ("clean", []))

    def test_nested_group_clean(self):
        r, k = kinds(
            "eg = ExceptionGroup('x', [ExceptionGroup('y',"
            " [ValueError()])])\n")
        self.assertEqual(k, [])
        self.assertEqual(r["safe"]["nested_group"], 1)

    def test_tuple_exceptions_clean(self):
        _, k = kinds("eg = ExceptionGroup('x', (ValueError(),))\n")
        self.assertEqual(k, [])

    def test_subclass_clean(self):
        r, k = kinds(
            "class MyEG(ExceptionGroup):\n pass\n"
            "eg = MyEG('x', [ValueError()])\n")
        self.assertEqual(k, [])
        self.assertEqual(r["safe"]["subclass_construction"], 1)

    def test_same_source_exception_clean(self):
        _, k = kinds(
            "class Boom(Exception):\n pass\n"
            "eg = ExceptionGroup('x', [Boom()])\n")
        self.assertEqual(k, [])

    def test_bound_names_clean(self):
        _, k = kinds(
            "msg = 'x'\nerrs = [ValueError()]\n"
            "eg = ExceptionGroup(msg, errs)\n")
        self.assertEqual(k, [])

    def test_bound_instance_clean(self):
        _, k = kinds(
            "e = ValueError()\neg = ExceptionGroup('x', [e])\n")
        self.assertEqual(k, [])

    def test_fstring_message_clean(self):
        _, k = kinds("eg = ExceptionGroup(f'x{1}', [ValueError()])\n")
        self.assertEqual(k, [])

    def test_arity(self):
        _, k = kinds("eg = ExceptionGroup('x')\n")
        self.assertEqual(k, ["group_arity"])
        _, k = kinds("eg = ExceptionGroup('x', [ValueError()], 1)\n")
        self.assertEqual(k, ["group_arity"])

    def test_keyword_arity(self):
        _, k = kinds(
            "eg = ExceptionGroup(message='x',"
            " exceptions=[ValueError()])\n")
        self.assertEqual(k, ["group_arity"])

    def test_message_not_str(self):
        for src in ("ExceptionGroup(1, [ValueError()])",
                    "ExceptionGroup(b'x', [ValueError()])",
                    "ExceptionGroup(None, [ValueError()])"):
            _, k = kinds(f"eg = {src}\n")
            self.assertEqual(k, ["group_message_not_str"], src)

    def test_empty_exceptions(self):
        for excs in ("[]", "()", "''"):
            _, k = kinds(f"eg = ExceptionGroup('x', {excs})\n")
            self.assertEqual(k, ["group_exceptions_empty"], excs)

    def test_not_sequence(self):
        for excs in ("ValueError()", "{ValueError()}", "{'a': 1}",
                     "(e for e in [])", "[e for e in []]", "1"):
            _, k = kinds(f"eg = ExceptionGroup('x', {excs})\n")
            self.assertEqual(k, ["group_exceptions_not_sequence"], excs)

    def test_item_not_exception(self):
        for item in ("1", "'boom'", "ValueError", "None", "[1]"):
            _, k = kinds(f"eg = ExceptionGroup('x', [{item}])\n")
            self.assertEqual(k, ["group_item_not_exception"], item)

    def test_item_function_not_exception(self):
        _, k = kinds(
            "def helper():\n pass\n"
            "eg = ExceptionGroup('x', [helper])\n")
        self.assertEqual(k, ["group_item_not_exception"])

    def test_base_nested_in_exception_group(self):
        for item in ("KeyboardInterrupt()", "SystemExit()",
                     "GeneratorExit()", "BaseException()"):
            _, k = kinds(f"eg = ExceptionGroup('x', [{item}])\n")
            self.assertEqual(k, ["group_base_exception_nested"], item)

    def test_same_source_base_nested(self):
        _, k = kinds(
            "class Halt(BaseException):\n pass\n"
            "eg = ExceptionGroup('x', [Halt()])\n")
        self.assertEqual(k, ["group_base_exception_nested"])

    def test_base_group_holding_base_nested(self):
        _, k = kinds(
            "eg = ExceptionGroup('x', [BaseExceptionGroup('y',"
            " [KeyboardInterrupt()])])\n")
        self.assertIn("group_base_exception_nested", k)

    def test_base_group_holding_only_exceptions_nested_clean(self):
        _, k = kinds(
            "eg = ExceptionGroup('x', [BaseExceptionGroup('y',"
            " [ValueError()])])\n")
        self.assertEqual(k, [])

    def test_except_star_clean(self):
        r, k = kinds(
            "try:\n raise ExceptionGroup('x', [ValueError()])\n"
            "except* ValueError as eg:\n pass\n")
        self.assertEqual(k, [])
        self.assertEqual(r["safe"]["except_star"], 1)

    def test_except_star_tuple_clean(self):
        _, k = kinds(
            "try:\n pass\nexcept* (ValueError, TypeError):\n pass\n")
        self.assertEqual(k, [])

    def test_except_star_group_type(self):
        for h in ("ExceptionGroup", "BaseExceptionGroup",
                   "(ValueError, ExceptionGroup)"):
            _, k = kinds(f"try:\n pass\nexcept* {h}:\n pass\n")
            self.assertEqual(k, ["except_star_group_type"], h)

    def test_except_star_subclass_group_type(self):
        _, k = kinds(
            "class MyEG(ExceptionGroup):\n pass\n"
            "try:\n pass\nexcept* MyEG:\n pass\n")
        self.assertEqual(k, ["except_star_group_type"])

    def test_except_star_non_exception(self):
        for h in ("1", "list[int]", "ValueError | TypeError",
                   "(ValueError, 1)"):
            _, k = kinds(f"try:\n pass\nexcept* {h}:\n pass\n")
            self.assertEqual(k, ["except_star_non_exception"], h)

    def test_except_star_plain_class(self):
        _, k = kinds(
            "class Plain:\n pass\n"
            "try:\n pass\nexcept* Plain:\n pass\n")
        self.assertEqual(k, ["except_star_non_exception"])

    def test_plain_except_group_outside_denominator(self):
        r, k = kinds(
            "try:\n pass\nexcept ExceptionGroup:\n pass\n")
        self.assertEqual((r["verdict"], k), ("no_sites", []))

    def test_split_clean(self):
        r, k = kinds(
            "eg = ExceptionGroup('x', [ValueError()])\n"
            "a, b = eg.split(ValueError)\n")
        self.assertEqual(k, [])
        self.assertEqual(r["safe"]["split"], 1)

    def test_split_tuple_and_callable_clean(self):
        _, k = kinds(
            "eg = ExceptionGroup('x', [ValueError()])\n"
            "eg.split((ValueError, TypeError))\n"
            "eg.subgroup(lambda e: True)\n")
        self.assertEqual(k, [])

    def test_split_group_type_clean(self):
        _, k = kinds(
            "eg = ExceptionGroup('x', [ValueError()])\n"
            "eg.split(ExceptionGroup)\n")
        self.assertEqual(k, [])

    def test_split_condition_invalid(self):
        for cond in ("1", "'ValueError'", "[ValueError]", "list[int]",
                     "(ValueError, 1)", "None"):
            _, k = kinds(
                "eg = ExceptionGroup('x', [ValueError()])\n"
                f"eg.split({cond})\n")
            self.assertEqual(k, ["split_condition_invalid"], cond)

    def test_subgroup_condition_invalid(self):
        _, k = kinds(
            "eg = ExceptionGroup('x', [ValueError()])\n"
            "eg.subgroup(1)\n")
        self.assertEqual(k, ["split_condition_invalid"])

    def test_split_shape(self):
        _, k = kinds(
            "eg = ExceptionGroup('x', [ValueError()])\neg.split()\n")
        self.assertEqual(k, ["split_shape"])
        _, k = kinds(
            "eg = ExceptionGroup('x', [ValueError()])\n"
            "eg.split(condition=ValueError)\n")
        self.assertEqual(k, ["split_shape"])

    def test_derive_clean(self):
        r, k = kinds(
            "eg = ExceptionGroup('x', [ValueError()])\n"
            "eg2 = eg.derive([TypeError()])\n")
        self.assertEqual(k, [])
        self.assertEqual(r["safe"]["derive"], 1)

    def test_derive_empty_and_item(self):
        _, k = kinds(
            "eg = ExceptionGroup('x', [ValueError()])\n"
            "eg.derive([])\n")
        self.assertEqual(k, ["group_exceptions_empty"])
        _, k = kinds(
            "eg = ExceptionGroup('x', [ValueError()])\n"
            "eg.derive([1])\n")
        self.assertEqual(k, ["group_item_not_exception"])

    def test_split_on_handler_name(self):
        _, k = kinds(
            "try:\n pass\nexcept* ValueError as eg:\n eg.split(1)\n")
        self.assertEqual(k, ["split_condition_invalid"])

    def test_foreign_split_outside_denominator(self):
        r, k = kinds("parts = 'a,b'.split(',')\n")
        self.assertEqual((r["verdict"], k, r["sites"]),
                         ("no_sites", [], 0))

    def test_shadowed_group_unknown(self):
        r, k = kinds(
            "class ExceptionGroup:\n pass\n"
            "eg = ExceptionGroup('x', [ValueError()])\n")
        self.assertEqual(k, [])
        self.assertEqual(r["verdict"], "unknown")

    def test_foreign_import_shadow_unknown(self):
        r, k = kinds(
            "from elsewhere import ExceptionGroup\n"
            "eg = ExceptionGroup('x', [ValueError()])\n")
        self.assertEqual((r["verdict"], k), ("unknown", []))

    def test_custom_new_subclass_unknown(self):
        r, k = kinds(
            "class MyEG(ExceptionGroup):\n"
            " def __new__(cls, *a):\n  return super().__new__(*a)\n"
            "eg = MyEG('x')\n")
        self.assertEqual((r["verdict"], k), ("unknown", []))

    def test_unprovable_message_unknown(self):
        r, k = kinds(
            "def f(msg):\n return ExceptionGroup(msg, [ValueError()])\n")
        self.assertEqual((r["verdict"], k), ("unknown", []))

    def test_unprovable_exceptions_unknown(self):
        r, k = kinds(
            "def f(errs):\n return ExceptionGroup('x', errs)\n")
        self.assertEqual((r["verdict"], k), ("unknown", []))

    def test_unprovable_item_unknown(self):
        r, k = kinds(
            "def f(e):\n return ExceptionGroup('x', [e])\n")
        self.assertEqual((r["verdict"], k), ("unknown", []))

    def test_foreign_handler_unknown(self):
        r, k = kinds(
            "from elsewhere import Boom\n"
            "try:\n pass\nexcept* Boom:\n pass\n")
        self.assertEqual((r["verdict"], k), ("unknown", []))

    def test_starred_unknown(self):
        r, k = kinds("eg = ExceptionGroup(*args)\n")
        self.assertEqual((r["verdict"], k), ("unknown", []))

    def test_nested_subclass_unknown(self):
        r, k = kinds(
            "def f():\n class MyEG(ExceptionGroup):\n  pass\n"
            " return MyEG\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_parse_error_unknown(self):
        r = scan({"a.py": "def broken(:\n"})
        self.assertEqual(r["verdict"], "unknown")

    def test_no_sites_never_clean(self):
        r = scan({"a.py": "x = 1\n"})
        self.assertEqual(r["verdict"], "no_sites")

    def test_bad_input_and_empty(self):
        self.assertEqual(scan("nope")["verdict"], "bad_input")
        self.assertEqual(scan({"a.py": 1})["verdict"], "bad_input")
        self.assertEqual(scan({})["verdict"], "no_sources")

    def test_identity_line_move_stable(self):
        a = scan({"a.py": "eg = ExceptionGroup(1, [ValueError()])\n"})
        b = scan({"a.py": "\n\n\neg = ExceptionGroup(1,"
                          " [ValueError()])\n"})
        self.assertEqual(a["findings"][0]["id"],
                         b["findings"][0]["id"])

    def test_test_exempt_opt_in(self):
        src = "eg = ExceptionGroup(1, [ValueError()])\n"
        r = scan({"tests/test_a.py": src})
        self.assertEqual((r["verdict"], r["exempted"]),
                         ("no_sites", 1))
        r = scan({"tests/test_a.py": src}, include_tests=True)
        self.assertEqual(r["verdict"], "findings")

    def test_exclusions_counted_unused_named(self):
        src = "eg = ExceptionGroup(1, [ValueError()])\n"
        fid = scan({"a.py": src})["findings"][0]["id"]
        r = scan({"a.py": src}, exclusions=(fid, "deadbeef"))
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["exclusions_used"], [fid])
        self.assertEqual(r["exclusions_unused"], ["deadbeef"])

    def test_ratchet_ok_regression_unknown(self):
        src = "eg = ExceptionGroup(1, [ValueError()])\n"
        r = scan({"a.py": src})
        fid = r["findings"][0]["id"]
        self.assertTrue(check_ratchet([fid], r)["passed"])
        self.assertFalse(check_ratchet([], r)["passed"])
        self.assertEqual(
            check_ratchet([fid], scan({"a.py": "x = (\n"}))["verdict"],
            "unknown_scan")
        self.assertEqual(check_ratchet("nope", r)["verdict"],
                         "bad_input")

    def test_denominator_counts_sites(self):
        r, k = kinds(
            "eg = ExceptionGroup('x', [ValueError()])\n"
            "try:\n pass\nexcept* ValueError:\n pass\n"
            "eg.split(ValueError)\n")
        self.assertEqual((r["sites"], k), (3, []))


if __name__ == "__main__":
    unittest.main()
