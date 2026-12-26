import unittest
from nomorals.agents.secret_compare import (
    scan_secret_comparisons as scan, check_ratchet, make_baseline,
    validate_baseline_transition)

def one(src, path="nomorals/auth.py", **kw):
    return scan({path: src}, **kw)

class SecretCompareTests(unittest.TestCase):
    def test_seeded_token_equality_red(self):
        r = one("def check(provided, expected_token):\n    return provided == expected_token\n")
        self.assertEqual(r["verdict"], "findings")
        self.assertEqual(r["sites"][0]["kind"], "secret_equality")

    def test_compare_digest_green(self):
        r = one("import hmac\ndef check(a, expected_token):\n    return hmac.compare_digest(a, expected_token)\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["safe_compare_digest"], 1)

    def test_password_and_attribute_and_dict_key(self):
        r = one("def f(req, user):\n    a = req.password != user.password\n    b = req['api_key'] == 'x'\n    return a or b\n")
        self.assertEqual(len(r["sites"]), 2)

    def test_non_secret_classified_never_flagged(self):
        r = one("def f(a, b):\n    return a == b or a.startswith('x')\n")
        self.assertEqual(r["verdict"], "no_secret_sites")
        self.assertGreaterEqual(r["counts"]["non_secret_comparisons"], 2)

    def test_empty_and_len_checks_safe(self):
        r = one("def f(token):\n    return token == '' or token is None or len(token) == 32\n")
        self.assertEqual(r["sites"], [])
        self.assertGreaterEqual(r["counts"]["safe_empty_or_len"], 1)

    def test_membership(self):
        r = one("def f(provided, valid_tokens):\n    return provided in valid_tokens\n")
        self.assertEqual(r["sites"][0]["kind"], "secret_membership")

    def test_prefix(self):
        r = one("def f(provided, expected_signature):\n    return provided.startswith(expected_signature)\n")
        self.assertEqual(r["sites"][0]["kind"], "secret_prefix")

    def test_digest_equality(self):
        r = one("def f(a_digest, b_digest):\n    return a_digest == b_digest\n")
        self.assertEqual(len(r["sites"]), 1)

    def test_test_files_exempt_and_opt_in(self):
        src = "def test_x():\n    assert token == 'abc'\n"
        r = one(src, path="tests/test_auth.py")
        self.assertEqual(r["counts"]["test_files_exempt"], 1)
        r2 = one(src, path="tests/test_auth.py", include_tests=True)
        self.assertEqual(len(r2["sites"]), 1)

    def test_line_move_identity_stable(self):
        a = one("def f(t, expected_token):\n    return t == expected_token\n")
        b = one("\n\n\ndef f(t, expected_token):\n    return t == expected_token\n")
        self.assertEqual(a["sites"][0]["id"], b["sites"][0]["id"])

    def test_garbage_empty_parse(self):
        self.assertEqual(scan("nope")["verdict"], "bad_input")
        self.assertEqual(scan({})["verdict"], "no_sources")
        self.assertEqual(one("def broken(:\n")["verdict"], "unknown")

    def test_exclusions_counted_unused_named_all_excluded_unknown(self):
        r = scan({"nomorals/a.py": "x = token == y\n"}, exclusions=["nomorals/a.py", "nope/*"])
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unused_exclusions"], ["nope/*"])

    def test_ratchet_new_site_despite_falling_total(self):
        old = scan({"nomorals/a.py": "a = token == x\nb = password == y\n"})
        base = make_baseline(old, recorded_at=100)
        new = scan({"nomorals/a.py": "c = otp_code == z\n"})
        # otp_code contains otp -> new site, total fell 2->1
        r = check_ratchet(new, base, now=200)
        self.assertEqual(r["verdict"], "regression")
        self.assertEqual(r["problems"][0]["kind"], "new_sites")

    def test_ratchet_ok_and_removed_named(self):
        old = scan({"nomorals/a.py": "a = token == x\n"})
        base = make_baseline(old, recorded_at=100)
        new = scan({"nomorals/a.py": "import hmac\na = hmac.compare_digest(token, x)\n"})
        r = check_ratchet(new, base, now=200)
        self.assertEqual(r["verdict"], "ratchet_ok")
        self.assertEqual(len(r["removed_sites"]), 1)

    def test_stale_future_unknown_widening(self):
        s = scan({"nomorals/a.py": "a = token == x\n"})
        base = make_baseline(s, recorded_at=100)
        self.assertEqual(check_ratchet(s, base, now=10**9, max_age_s=10)["verdict"], "regression")
        self.assertEqual(check_ratchet(s, base, now=50)["verdict"], "regression")
        self.assertEqual(check_ratchet({"verdict": "unknown"}, base)["verdict"], "unknown_scan")
        widened = scan({"nomorals/a.py": "a = token == x\n", "nomorals/b.py": "b = 1\n"},
                       exclusions=["nomorals/b.py"])
        self.assertEqual(check_ratchet(widened, base, now=200)["verdict"], "regression")

    def test_transition_blessing_refused(self):
        old = {"site_ids": ["a"], "exclusions": []}
        new = {"site_ids": ["a", "b"], "exclusions": []}
        self.assertEqual(validate_baseline_transition(old, new)["verdict"], "regression")
        self.assertEqual(validate_baseline_transition(new, old)["verdict"], "tighten_only_ok")

    def test_chained_compare_and_qualname(self):
        r = one("class Auth:\n    def check(self, provided):\n        return provided == self.expected_token\n")
        self.assertIn("Auth.check", r["sites"][0]["id"])

if __name__ == "__main__":
    unittest.main()
