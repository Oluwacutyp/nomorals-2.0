import unittest
from nomorals.agents.float_money import (
    scan_float_money, check_ratchet, validate_baseline_transition, make_baseline)

def scan(src, path="nomorals/finance/x.py", **kw):
    return scan_float_money({path: src}, **kw)

class FloatMoney(unittest.TestCase):
    def test_seeded_float_amount_red_int_kobo_green(self):
        r = scan("amount = 19.99\n")
        self.assertEqual(r["verdict"], "float_money_found")
        self.assertEqual(r["sites"][0]["kind"], "float_money_assignment")
        r2 = scan("amount_kobo = 1999\n")
        self.assertEqual(r2["verdict"], "clean"); self.assertGreater(r2["counts"]["safe_money"], 0)
    def test_decimal_safe(self):
        r = scan("from decimal import Decimal\nprice = Decimal('19.99')\n")
        self.assertEqual(r["verdict"], "clean")
    def test_float_call_and_division(self):
        r = scan("balance = float(raw)\nfee = total / 100\n")
        kinds = [s["detail"] for s in r["sites"]]
        self.assertEqual(len(r["sites"]), 2)
        self.assertIn("float_call", kinds[0]); self.assertIn("true_division", kinds[1])
    def test_annotation_param_and_field(self):
        r = scan("def charge(amount: float):\n    pass\nclass C:\n    price: float\n")
        self.assertEqual([s["kind"] for s in r["sites"]],
                         ["float_money_annotation", "float_money_annotation"])
    def test_keyword_argument(self):
        r = scan("send(amount=5.5)\n")
        self.assertEqual(r["sites"][0]["kind"], "float_money_argument")
    def test_return_in_money_function(self):
        r = scan("def compute_price(x):\n    return x * 1.5\n", path="nomorals/misc.py")
        self.assertEqual(r["sites"][0]["kind"], "float_money_return")
    def test_standalone_conversion(self):
        r = scan("print(float(amount_kobo))\n")
        self.assertEqual([s["kind"] for s in r["sites"]], ["float_money_conversion"])
    def test_round_money(self):
        r = scan("x = round(amount, 2)\n")
        self.assertEqual(r["sites"][0]["kind"], "money_round_float")
    def test_non_money_float_not_flagged(self):
        r = scan("ratio = 0.5\nscore = float(raw)\namount_kobo = 100\n", path="nomorals/misc.py")
        self.assertEqual(r["verdict"], "clean"); self.assertEqual(r["sites"], [])
    def test_shadowed_float(self):
        r = scan("def f(float):\n    return float(amount)\n")
        self.assertEqual(r["sites"], []); self.assertEqual(r["counts"]["shadowed_float"], 1)
    def test_test_files_exempt_opt_in(self):
        src = {"tests/test_x.py": "amount = 1.5\n", "nomorals/finance/x.py": "amount_kobo = 1\n"}
        self.assertEqual(scan_float_money(src)["verdict"], "clean")
        self.assertEqual(scan_float_money(src, include_tests=True)["verdict"], "float_money_found")
    def test_identity_stable_across_line_moves(self):
        a = scan("amount = 1.5\n")["sites"][0]["id"]
        b = scan("\n\n\namount = 1.5\n")["sites"][0]["id"]
        self.assertEqual(a, b)
    def test_garbage_empty_parse_no_money(self):
        self.assertEqual(scan_float_money([])["verdict"], "bad_input")
        self.assertEqual(scan_float_money({})["verdict"], "no_sources")
        self.assertEqual(scan("def broken(:\n")["verdict"], "unknown")
        self.assertEqual(scan("ratio = 0.5\n", path="nomorals/misc.py")["verdict"], "no_money_sites")
    def test_exclusions_counted_unused_all_excluded(self):
        src = {"nomorals/finance/x.py": "amount = 1.5\n"}
        r = scan_float_money(src, exclusions=["nomorals/finance/*", "nomorals/nope/*"])
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unused_exclusions"], ["nomorals/nope/*"])
    def test_ratchet_new_site_despite_falling_total(self):
        base_scan = scan("amount = 1.5\nprice = 2.5\n")
        baseline = make_baseline(base_scan, "2026-12-26")
        worse = scan("fee = 0.5\n")
        r = check_ratchet(worse, baseline, today="2026-12-26")
        self.assertEqual(r["verdict"], "regression"); self.assertTrue(r["new_sites"])
        better = scan("amount_kobo = 100\n")
        self.assertEqual(check_ratchet(better, baseline, today="2026-12-26")["verdict"], "ok")
    def test_ratchet_stale_future_unknown_widening(self):
        baseline = make_baseline(scan("amount_kobo = 1\n"), "2026-01-01")
        r = check_ratchet(scan("amount_kobo = 2\n"), baseline, today="2026-12-26")
        self.assertIn("stale_baseline", r["notes"])
        r2 = check_ratchet(scan("amount_kobo = 2\n"),
                           make_baseline(scan("amount_kobo = 1\n"), "2027-01-01"),
                           today="2026-12-26")
        self.assertIn("future_baseline", r2["notes"])
        self.assertEqual(check_ratchet(scan("def broken(:\n"), baseline)["verdict"], "unknown")
        excl = scan_float_money({"a/x.py": "amount = 1.5\n", "b/y.py": "amount_kobo = 1\n"},
                                exclusions=["a/*"])
        self.assertEqual(check_ratchet(excl, baseline)["verdict"], "regression")
    def test_transition_tighten_only(self):
        old = make_baseline(scan("amount = 1.5\n"), "2026-12-26")
        blessed = {"sites": old["sites"] + ["x:y:z#1"], "exclusions": []}
        self.assertEqual(validate_baseline_transition(old, blessed)["verdict"], "regression")
        widened = {"sites": old["sites"], "exclusions": ["a/*"]}
        self.assertEqual(validate_baseline_transition(old, widened)["verdict"], "regression")
        shrunk = {"sites": [], "exclusions": []}
        self.assertEqual(validate_baseline_transition(old, shrunk)["verdict"], "ok")
    def test_augassign_and_attribute_and_dict_key(self):
        r = scan("balance += 0.5\nself.price = 9.99\nd = {}\nd['amount'] = 1.5\n")
        self.assertEqual(len(r["sites"]), 3)
    def test_kwargs_unknown_named(self):
        r = scan("charge_money(**opts)\namount_kobo = 1\n")
        self.assertEqual(r["counts"]["unknown"], 1)

if __name__ == "__main__":
    unittest.main()
