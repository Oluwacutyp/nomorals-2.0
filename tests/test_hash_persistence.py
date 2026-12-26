import unittest

from nomorals.agents.hash_persistence import (
    check_ratchet, make_baseline, scan_hash_persistence,
    validate_baseline_transition)


def scan(src, path="nomorals/x.py", **kw):
    return scan_hash_persistence({path: src}, **kw)


class HashPersistenceTests(unittest.TestCase):
    def test_seeded_fingerprint_red_sha256_green(self):
        bad = scan("def f(rec):\n    fingerprint = hash(rec)\n")
        self.assertEqual(bad["verdict"], "unstable_identity_found")
        self.assertEqual(bad["sites"][0]["kind"],
                         "hash_persistent_identity")
        good = scan("import hashlib\n"
                    "def f(rec):\n"
                    "    fingerprint = hashlib.sha256(rec).hexdigest()\n")
        self.assertEqual(good["verdict"], "clean")
        self.assertEqual(good["denominator"]["stable_digest_sites"], 1)

    def test_security_and_partition_kinds(self):
        r = scan("def f(u):\n    token = hash(u)\n"
                 "    bucket = hash(u) % 16\n")
        kinds = {s["kind"] for s in r["sites"]}
        self.assertEqual(kinds, {"hash_security_context",
                                 "hash_partitioning"})

    def test_id_persistent(self):
        r = scan("def f(obj):\n    record_id = id(obj)\n")
        self.assertEqual(r["sites"][0]["kind"], "id_persistent_identity")

    def test_in_memory_counted_not_flagged(self):
        r = scan("def f(x):\n    seen = {hash(x): 1}\n    n = hash(x) % 8\n"
                 "    return n\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["denominator"]["in_memory_sites"], 2)

    def test_dunder_hash_safe(self):
        r = scan("class C:\n    def __hash__(self):\n"
                 "        return hash(self.name)\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["denominator"]["in_memory_sites"], 1)

    def test_literal_int_stable(self):
        r = scan("def f():\n    fingerprint = hash(42)\n"
                 "    other_key = hash((1, -2))\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["denominator"]["stable_literal_sites"], 2)

    def test_attribute_dictkey_keyword_contexts(self):
        r = scan("def f(self, x, store):\n"
                 "    self.cache_key = hash(x)\n"
                 "    store.put({'etag': hash(x)})\n"
                 "    save(fingerprint=hash(x))\n")
        self.assertEqual(len(r["sites"]), 3)

    def test_persist_call_and_returned_identity(self):
        r = scan("def make_stable_id(x):\n    return hash(x)\n"
                 "def g(x):\n    persist(hash(x))\n")
        kinds = [s["kind"] for s in r["sites"]]
        self.assertIn("hash_returned_identity", kinds)
        self.assertIn("hash_persistent_identity", kinds)

    def test_builtins_forms_resolved(self):
        r = scan("import builtins\nfrom builtins import hash as bh\n"
                 "def f(x):\n    a_key = builtins.hash(x)\n"
                 "    b_key = bh(x)\n")
        self.assertEqual(len(r["sites"]), 2)

    def test_shadowed_and_unknown_receiver_never_guessed(self):
        r = scan("def f(hash, obj):\n    fingerprint = hash(obj)\n"
                 "    other_key = obj.hash(obj)\n")
        self.assertEqual(r["sites"], [])
        self.assertEqual(r["denominator"]["shadowed_sites"], 1)
        self.assertEqual(r["denominator"]["unknown_receivers"], 1)

    def test_local_definition_shadows(self):
        r = scan("def hash(x):\n    return 1\n"
                 "def f(x):\n    fingerprint = hash(x)\n")
        self.assertEqual(r["sites"], [])
        self.assertEqual(r["denominator"]["shadowed_sites"], 1)

    def test_modulo_in_durable_path(self):
        r = scan("def f(x):\n    n = hash(x) % 4\n",
                 path="nomorals/storage/shards.py")
        self.assertEqual(r["sites"][0]["kind"], "hash_partitioning")

    def test_test_files_exempt_opt_in(self):
        src = "def f(x):\n    fingerprint = hash(x)\n"
        r = scan(src, path="tests/test_x.py")
        self.assertEqual(r["denominator"]["test_files_exempt"], 1)
        r2 = scan(src, path="tests/test_x.py", include_tests=True)
        self.assertEqual(len(r2["sites"]), 1)

    def test_identity_stable_across_line_moves(self):
        a = scan("def f(x):\n    fingerprint = hash(x)\n")
        b = scan("\n\n\ndef f(x):\n    fingerprint = hash(x)\n")
        self.assertEqual(a["sites"][0]["id"], b["sites"][0]["id"])

    def test_garbage_empty_parse_no_sites(self):
        self.assertEqual(scan_hash_persistence("x")["verdict"],
                         "bad_input")
        self.assertEqual(scan_hash_persistence({})["verdict"],
                         "no_sources")
        self.assertEqual(scan("def f(:\n")["verdict"], "unknown")
        self.assertEqual(scan("x = 1\n")["verdict"], "no_hash_sites")
        self.assertEqual(scan("x = 1\n", exclusions="x")["verdict"],
                         "bad_input")

    def test_exclusions_counted_unused_all_excluded_unknown(self):
        src = {"nomorals/a.py": "def f(x):\n    k_key = hash(x)\n",
               "nomorals/b.py": "y = 1\n"}
        r = scan_hash_persistence(src, exclusions=["nomorals/a.py",
                                                   "nomorals/zzz"])
        self.assertEqual(r["sites"], [])
        self.assertEqual(r["exclusions_unused"], ["nomorals/zzz"])
        r2 = scan_hash_persistence(src, exclusions=["nomorals"])
        self.assertEqual(r2["verdict"], "unknown")

    def test_ratchet_new_site_despite_falling_total(self):
        old = scan("def f(x):\n    a_key = hash(x)\n"
                   "    b_key = hash(x)\n")
        base = make_baseline(old, recorded_at="2026-12-26T00:00:00+00:00")
        new = scan("def f(x):\n    a_key = hash(x)\n"
                   "def g(x):\n    c_key = hash(x)\n")
        r = check_ratchet(new, base, now="2026-12-26")
        self.assertEqual(r["verdict"], "regression")
        self.assertEqual(len(r["new_sites"]), 1)
        self.assertEqual(len(r["removed_sites"]), 1)

    def test_ratchet_stale_future_unknown_widening(self):
        s = scan("def f(x):\n    a_key = hash(x)\n")
        base = make_baseline(s, recorded_at="2026-01-01T00:00:00+00:00")
        self.assertEqual(check_ratchet(s, base, now="2026-12-26")
                         ["verdict"], "stale_baseline")
        base2 = make_baseline(s, recorded_at="2027-01-01T00:00:00+00:00")
        self.assertEqual(check_ratchet(s, base2, now="2026-12-26")
                         ["verdict"], "future_baseline")
        bad = scan("def f(:\n")
        self.assertEqual(check_ratchet(bad, base, now="2026-12-26")
                         ["verdict"], "unknown")
        wide = scan_hash_persistence(
            {"nomorals/x.py": "def f(x):\n    a_key = hash(x)\n",
             "nomorals/y.py": "z = 1\n"}, exclusions=["nomorals/y.py"])
        base3 = make_baseline(s, recorded_at="2026-12-26T00:00:00+00:00")
        self.assertEqual(check_ratchet(wide, base3, now="2026-12-26")
                         ["verdict"], "exclusion_widening")

    def test_transition_tighten_only(self):
        old = {"sites": ["a#1"], "exclusions": []}
        blessed = {"sites": ["a#1", "b#1"], "exclusions": []}
        self.assertEqual(validate_baseline_transition(old, blessed)
                         ["verdict"], "regression")
        widened = {"sites": ["a#1"], "exclusions": ["nomorals/y.py"]}
        self.assertEqual(validate_baseline_transition(old, widened)
                         ["verdict"], "regression")
        tighter = {"sites": [], "exclusions": []}
        self.assertEqual(validate_baseline_transition(old, tighter)
                         ["verdict"], "ok")
        self.assertEqual(validate_baseline_transition(old, {"x": 1})
                         ["verdict"], "bad_input")


if __name__ == "__main__":
    unittest.main()
