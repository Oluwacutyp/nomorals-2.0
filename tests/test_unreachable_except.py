import unittest

from nomorals.agents.unreachable_except import ratchet, scan


def src(body):
    return {"mod.py": body}


def kinds(result):
    return [f["kind"] for f in result["findings"]]


SEED_RED = (
    "def f():\n"
    "    try:\n"
    "        g()\n"
    "    except Exception:\n"
    "        return 1\n"
    "    except ValueError:\n"
    "        return 2\n"
)
SEED_GREEN = (
    "def f():\n"
    "    try:\n"
    "        g()\n"
    "    except ValueError:\n"
    "        return 2\n"
    "    except Exception:\n"
    "        return 1\n"
)


class TestUnreachableExcept(unittest.TestCase):
    def test_seed_red_shadowed(self):
        r = scan(src(SEED_RED))
        self.assertEqual(r["status"], "findings")
        self.assertEqual(kinds(r), ["shadowed_handler"])
        self.assertIn("ValueError<=Exception",
                      r["findings"][0]["detail"])

    def test_seed_green_specific_first(self):
        r = scan(src(SEED_GREEN))
        self.assertEqual(r["status"], "clean")
        self.assertEqual(r["counts"]["sites"], 2)
        self.assertEqual(r["counts"]["safe"], 2)

    def test_duplicate_handler(self):
        r = scan(src(
            "try:\n    g()\nexcept ValueError:\n    pass\n"
            "except ValueError:\n    pass\n"))
        self.assertEqual(kinds(r), ["duplicate_handler"])

    def test_subclass_shadowed(self):
        r = scan(src(
            "try:\n    g()\nexcept OSError:\n    pass\n"
            "except FileNotFoundError:\n    pass\n"))
        self.assertEqual(kinds(r), ["shadowed_handler"])
        self.assertIn("FileNotFoundError<=OSError",
                      r["findings"][0]["detail"])

    def test_siblings_safe(self):
        r = scan(src(
            "try:\n    g()\nexcept KeyError:\n    pass\n"
            "except ValueError:\n    pass\n"))
        self.assertEqual(r["status"], "clean")

    def test_partially_shadowed_tuple(self):
        r = scan(src(
            "try:\n    g()\nexcept LookupError:\n    pass\n"
            "except (ValueError, KeyError):\n    pass\n"))
        self.assertEqual(kinds(r), ["partially_shadowed_handler"])
        self.assertIn("KeyError<=LookupError",
                      r["findings"][0]["detail"])

    def test_tuple_fully_shadowed(self):
        r = scan(src(
            "try:\n    g()\nexcept Exception:\n    pass\n"
            "except (ValueError, KeyError):\n    pass\n"))
        self.assertEqual(kinds(r), ["shadowed_handler"])

    def test_earlier_tuple_covers(self):
        r = scan(src(
            "try:\n    g()\nexcept (ValueError, KeyError):\n"
            "    pass\nexcept KeyError:\n    pass\n"))
        self.assertEqual(kinds(r), ["shadowed_handler"])

    def test_base_exception_covers_unknown(self):
        r = scan(src(
            "try:\n    g()\nexcept BaseException:\n    pass\n"
            "except CustomError:\n    pass\n"))
        self.assertEqual(kinds(r), ["shadowed_handler"])

    def test_alias_ioerror(self):
        r = scan(src(
            "try:\n    g()\nexcept IOError:\n    pass\n"
            "except PermissionError:\n    pass\n"))
        self.assertEqual(kinds(r), ["shadowed_handler"])

    def test_builtins_spelling(self):
        r = scan(src(
            "try:\n    g()\nexcept builtins.Exception:\n    pass\n"
            "except ValueError:\n    pass\n"))
        self.assertEqual(kinds(r), ["shadowed_handler"])

    def test_local_class_hierarchy(self):
        r = scan(src(
            "class MyErr(ValueError):\n    pass\n"
            "try:\n    g()\nexcept ValueError:\n    pass\n"
            "except MyErr:\n    pass\n"))
        self.assertEqual(kinds(r), ["shadowed_handler"])

    def test_local_class_specific_first_safe(self):
        r = scan(src(
            "class MyErr(ValueError):\n    pass\n"
            "try:\n    g()\nexcept MyErr:\n    pass\n"
            "except ValueError:\n    pass\n"))
        self.assertEqual(r["status"], "clean")

    def test_unknown_custom_later(self):
        r = scan(src(
            "try:\n    g()\nexcept Exception:\n    pass\n"
            "except CustomError:\n    pass\n"))
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["counts"]["unknown"], 1)
        self.assertEqual(r["findings"], [])

    def test_unknown_earlier_alias(self):
        r = scan(src(
            "try:\n    g()\nexcept CustomError:\n    pass\n"
            "except ValueError:\n    pass\n"))
        self.assertEqual(r["status"], "unknown")

    def test_attribute_spelling_unknown(self):
        r = scan(src(
            "try:\n    g()\nexcept Exception:\n    pass\n"
            "except errors.ValueError:\n    pass\n"))
        self.assertEqual(r["status"], "unknown")

    def test_dynamic_type_unknown(self):
        r = scan(src(
            "try:\n    g()\nexcept Exception:\n    pass\n"
            "except make_error():\n    pass\n"))
        self.assertEqual(r["status"], "unknown")

    def test_shadowed_builtin_unknown(self):
        r = scan(src(
            "ValueError = make()\n"
            "try:\n    g()\nexcept Exception:\n    pass\n"
            "except ValueError:\n    pass\n"))
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["findings"], [])

    def test_redefined_local_unknown(self):
        r = scan(src(
            "class MyErr(ValueError):\n    pass\n"
            "class MyErr(KeyError):\n    pass\n"
            "try:\n    g()\nexcept Exception:\n    pass\n"
            "except MyErr:\n    pass\n"))
        self.assertEqual(r["status"], "unknown")

    def test_partial_with_unknown_member(self):
        r = scan(src(
            "try:\n    g()\nexcept LookupError:\n    pass\n"
            "except (KeyError, CustomError):\n    pass\n"))
        self.assertEqual(kinds(r), ["partially_shadowed_handler"])
        self.assertIn("unknown:CustomError",
                      r["findings"][0]["detail"])

    def test_single_handler_not_site(self):
        r = scan(src("try:\n    g()\nexcept Exception:\n    pass\n"))
        self.assertEqual(r["status"], "no_sites")
        self.assertEqual(r["counts"]["sites"], 0)

    def test_except_star_shadowed(self):
        r = scan(src(
            "try:\n    g()\nexcept* Exception:\n    pass\n"
            "except* ValueError:\n    pass\n"))
        self.assertEqual(kinds(r), ["shadowed_handler"])

    def test_nested_try_in_handler(self):
        r = scan(src(
            "try:\n    g()\nexcept ValueError:\n"
            "    try:\n        h()\n"
            "    except Exception:\n        pass\n"
            "    except KeyError:\n        pass\n"))
        self.assertEqual(kinds(r), ["shadowed_handler"])

    def test_identity_stable_across_line_moves(self):
        moved = "\n\n\n" + SEED_RED
        a = scan(src(SEED_RED))["findings"][0]["identity"]
        b = scan(src(moved))["findings"][0]["identity"]
        self.assertEqual(a, b)

    def test_duplicates_distinct(self):
        body = SEED_RED + SEED_RED.replace("def f", "def h")
        r = scan(src(body))
        ids = [f["identity"] for f in r["findings"]]
        self.assertEqual(len(ids), 2)
        self.assertEqual(len(set(ids)), 2)

    def test_garbage_and_empty(self):
        self.assertEqual(scan("nope")["status"], "bad_input")
        self.assertEqual(scan({})["status"], "no_sources")
        self.assertEqual(scan({"a.py": 3})["status"], "bad_input")

    def test_parse_error_unknown(self):
        r = scan(src("def broken(:\n"))
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["counts"]["unknown"], 1)

    def test_exempt_tests_opt_in(self):
        sources = {"tests/test_x.py": SEED_RED}
        self.assertEqual(scan(sources)["status"], "findings")
        r = scan(sources, exempt_tests=True)
        self.assertEqual(r["counts"]["exempt_tests"], 1)
        self.assertEqual(r["findings"], [])

    def test_exclusions_counted_and_unused_named(self):
        ident = scan(src(SEED_RED))["findings"][0]["identity"]
        r = scan(src(SEED_RED), exclusions=[ident, "deadbeef00"])
        self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(r["unused_exclusions"], ["deadbeef00"])
        self.assertEqual(r["status"], "clean")

    def test_ratchet_ok_and_regression(self):
        ident = scan(src(SEED_RED))["findings"][0]["identity"]
        self.assertEqual(
            ratchet(scan(src(SEED_RED)), [ident])["status"], "ok")
        self.assertEqual(
            ratchet(scan(src(SEED_RED)), [])["status"],
            "regression")

    def test_ratchet_falling_total_still_regression(self):
        two = SEED_RED + SEED_RED.replace("def f", "def h")
        baseline = [f["identity"]
                    for f in scan(src(two))["findings"]]
        other = SEED_RED.replace("ValueError", "KeyError")
        r = ratchet(scan(src(other)), baseline)
        self.assertEqual(r["status"], "regression")
        self.assertEqual(len(r["new"]), 1)

    def test_ratchet_unknown_cannot_pass(self):
        r = scan(src(
            "try:\n    g()\nexcept Exception:\n    pass\n"
            "except CustomError:\n    pass\n"))
        self.assertEqual(ratchet(r, [])["status"], "unknown")
        self.assertEqual(ratchet(scan({}), [])["status"], "unknown")
        self.assertEqual(ratchet("junk", [])["status"], "bad_input")
        self.assertEqual(
            ratchet(scan(src(SEED_RED)), "junk")["status"],
            "bad_input")

    def test_denominator_named(self):
        r = scan(src(SEED_GREEN + SEED_RED.replace("def f", "def h")))
        self.assertEqual(r["counts"]["sites"], 4)
        self.assertEqual(r["by_kind"], {"shadowed_handler": 1})


if __name__ == "__main__":
    unittest.main()
