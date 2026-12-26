"""Workshop 27: insecure-randomness ratchet seed faults."""
import unittest

from nomorals.agents.insecure_random import (
    check_ratchet,
    make_baseline,
    scan_insecure_random,
    validate_baseline_transition,
)

NOW = 1_800_000_000.0


def scan(src, path="nomorals/auth/tokens.py", **kw):
    return scan_insecure_random({path: src}, **kw)


class InsecureRandomTests(unittest.TestCase):
    def test_seeded_token_red_secrets_green(self):
        bad = scan("import random\ntoken = random.getrandbits(64)\n",
                   path="nomorals/tools/mint.py")
        self.assertEqual(bad["verdict"], "flagged_found")
        self.assertEqual(bad["sites"][0]["kind"], "security_random")
        self.assertEqual(bad["sites"][0]["context"], "token")
        good = scan("import secrets\ntoken = secrets.token_hex(32)\n",
                    path="nomorals/tools/mint.py")
        self.assertEqual(good["verdict"], "clean")
        self.assertEqual(good["counts"]["secure_calls"], 1)

    def test_non_security_random_classified_not_flagged(self):
        r = scan("import random\ndef roll():\n    return random.randint(1, 6)\n",
                 path="nomorals/arena/dice.py")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["non_security_classified"], 1)
        self.assertEqual(r["denominator"], 1)

    def test_security_path_flags_any_draw(self):
        r = scan("import random\nx = random.random()\n")
        self.assertEqual(r["sites"][0]["kind"], "security_random")
        self.assertIn("security_path", r["sites"][0]["context"])

    def test_security_function_and_dict_and_keyword_contexts(self):
        src = ("import random\n"
               "def mint_otp():\n    return random.randint(0, 999999)\n"
               "def f(store):\n"
               "    store.save(session_id=random.getrandbits(32))\n"
               "    return {'reset_code': random.choice('abc')}\n")
        r = scan(src, path="nomorals/tools/mint.py")
        self.assertEqual(len(r["sites"]), 3)
        self.assertEqual({s["context"] for s in r["sites"]},
                         {"mint_otp", "session_id", "reset_code"})

    def test_from_import_and_alias(self):
        src = ("from random import choice as pick\n"
               "import random as rnd\n"
               "otp = pick('0123456789')\n"
               "nonce = rnd.randbytes(8)\n")
        r = scan(src, path="nomorals/tools/mint.py")
        self.assertEqual(len(r["sites"]), 2)
        self.assertEqual({s["detail"] for s in r["sites"]},
                         {"random.choice", "random.randbytes"})

    def test_rng_instance_vs_system_random(self):
        src = ("import random\n"
               "rng = random.Random()\n"
               "safe = random.SystemRandom()\n"
               "token = rng.getrandbits(64)\n"
               "other_token = safe.getrandbits(64)\n")
        r = scan(src, path="nomorals/tools/mint.py")
        self.assertEqual(len(r["sites"]), 1)
        self.assertEqual(r["sites"][0]["detail"], "Random.getrandbits")
        self.assertEqual(r["counts"]["secure_calls"], 1)

    def test_global_seed_mutation(self):
        r = scan("import random\nrandom.seed(42)\nx = random.random()\n",
                 path="nomorals/arena/dice.py")
        kinds = [s["kind"] for s in r["sites"]]
        self.assertEqual(kinds, ["global_seed_mutation"])
        self.assertEqual(r["counts"]["non_security_classified"], 1)

    def test_uuid1_flagged_uuid4_clean_uuid5_security(self):
        src = ("import uuid\n"
               "a = uuid.uuid1()\n"
               "b = uuid.uuid4()\n"
               "session_id = uuid.uuid5(uuid.NAMESPACE_DNS, 'x')\n"
               "c = uuid.uuid5(uuid.NAMESPACE_DNS, 'y')\n")
        r = scan(src, path="nomorals/tools/ids.py")
        self.assertEqual([s["kind"] for s in r["sites"]],
                         ["uuid1_time_mac", "deterministic_uuid_security"])
        self.assertEqual(r["counts"]["secure_calls"], 1)
        self.assertEqual(r["counts"]["non_security_classified"], 1)

    def test_time_derived_security_value(self):
        src = ("import time\nfrom datetime import datetime\n"
               "token = str(time.time())\n"
               "otp = int(datetime.now().timestamp())\n"
               "started = time.time()\n")
        r = scan(src, path="nomorals/tools/mint.py")
        self.assertEqual([s["kind"] for s in r["sites"]],
                         ["time_derived_security"] * 2)

    def test_shadowed_random_skipped_counted(self):
        src = ("import random\n"
               "def f(random):\n    token = random.getrandbits(8)\n"
               "def g():\n    token = random.getrandbits(8)\n")
        r = scan(src, path="nomorals/tools/mint.py")
        self.assertEqual(len(r["sites"]), 1)
        self.assertEqual(r["sites"][0]["qualname"], "g")
        self.assertEqual(r["counts"]["shadowed_skipped"], 1)

    def test_unknown_receiver_never_guessed(self):
        r = scan("def f(my_rng):\n    token = my_rng.choice('abc')\n",
                 path="nomorals/tools/mint.py")
        self.assertEqual(r["sites"], [])
        self.assertEqual(r["counts"]["unknown_receiver"], 1)

    def test_shuffle_of_security_sequence(self):
        src = ("import random\n"
               "def f(password_chars):\n    random.shuffle(password_chars)\n"
               "def g(cards):\n    random.shuffle(cards)\n")
        r = scan(src, path="nomorals/tools/mint.py")
        self.assertEqual(len(r["sites"]), 1)
        self.assertEqual(r["sites"][0]["context"], "password_chars")

    def test_test_files_exempt_opt_in(self):
        src = "import random\ntoken = random.getrandbits(8)\n"
        r = scan(src, path="tests/test_mint.py")
        self.assertEqual(r["verdict"], "unknown")  # nothing scanned
        self.assertEqual(r["counts"]["files_exempt_test"], 1)
        r2 = scan(src, path="tests/test_mint.py", include_test_files=True)
        self.assertEqual(r2["verdict"], "flagged_found")

    def test_identity_stable_across_line_moves(self):
        a = scan("import random\ntoken = random.random()\n",
                 path="nomorals/tools/mint.py")
        b = scan("\n\n\nimport random\n\ntoken = random.random()\n",
                 path="nomorals/tools/mint.py")
        self.assertEqual(a["sites"][0]["id"], b["sites"][0]["id"])

    def test_garbage_empty_parse_never_clean(self):
        self.assertEqual(scan_insecure_random("nope")["verdict"], "bad_input")
        self.assertEqual(scan_insecure_random({})["verdict"], "no_sources")
        self.assertEqual(scan("def broken(:\n")["verdict"], "unknown")
        self.assertEqual(scan("x = 1\n", path="nomorals/tools/a.py")["verdict"],
                         "no_random_sites")
        bad = scan_insecure_random({"a.py": 3})
        self.assertEqual((bad["verdict"], bad["field"]), ("bad_input", "sources"))

    def test_exclusions_counted_unused_named(self):
        src = "import random\ntoken = random.random()\n"
        r = scan_insecure_random(
            {"nomorals/tools/mint.py": src, "nomorals/tools/ok.py": "x=1\n"},
            exclusions=("nomorals/tools/mint.py", "nomorals/nope/*"))
        self.assertEqual(r["excluded"], ["nomorals/tools/mint.py"])
        self.assertEqual(r["unused_exclusions"], ["nomorals/nope/*"])
        allx = scan_insecure_random({"a.py": src}, exclusions=("a.py",))
        self.assertEqual(allx["verdict"], "unknown")

    def test_ratchet_new_site_regresses_despite_falling_total(self):
        base_src = ("import random\n"
                    "token = random.random()\n"
                    "nonce = random.random()\n")
        base = make_baseline(scan(base_src, path="nomorals/tools/mint.py"), NOW)
        worse = scan("import random\notp = random.random()\n",
                     path="nomorals/tools/mint.py")
        r = check_ratchet(worse, base, NOW + 60)
        self.assertEqual(r["verdict"], "regression")
        self.assertEqual(r["total_before"], 2)
        self.assertEqual(r["total_after"], 1)
        self.assertEqual(len(r["new_sites"]), 1)
        better = scan("import secrets\ntoken = secrets.token_hex(8)\n",
                      path="nomorals/tools/mint.py")
        self.assertEqual(check_ratchet(better, base, NOW + 60)["verdict"], "pass")

    def test_ratchet_stale_future_widening_unknown(self):
        base = make_baseline(scan("import random\ntoken = random.random()\n",
                                  path="nomorals/tools/mint.py"), NOW)
        clean = scan("import secrets\ntoken = secrets.token_hex(8)\n",
                     path="nomorals/tools/mint.py")
        self.assertEqual(check_ratchet(clean, base, NOW - 1)["verdict"],
                         "stale_baseline")
        self.assertEqual(
            check_ratchet(clean, base, NOW + 200 * 24 * 3600)["verdict"],
            "stale_baseline")
        widened = scan_insecure_random(
            {"nomorals/tools/mint.py": "import secrets\nt=secrets.token_hex(8)\n",
             "nomorals/tools/x.py": "x=1\n"},
            exclusions=("nomorals/tools/x.py",))
        r = check_ratchet(widened, base, NOW + 60)
        self.assertEqual((r["verdict"], r["reason"]),
                         ("regression", "exclusion_widening"))
        unknown = scan("def broken(:\n")
        self.assertEqual(check_ratchet(unknown, base, NOW + 60)["verdict"],
                         "unknown_scan")

    def test_transition_tighten_only(self):
        old = {"sites": ["a", "b"], "exclusions": [], "recorded_at": NOW}
        shrunk = {"sites": ["a"], "exclusions": [], "recorded_at": NOW + 1}
        self.assertEqual(validate_baseline_transition(old, shrunk)["verdict"],
                         "pass")
        blessed = {"sites": ["a", "b", "c"], "exclusions": [],
                   "recorded_at": NOW + 1}
        r = validate_baseline_transition(old, blessed)
        self.assertEqual((r["verdict"], r["reason"]),
                         ("regression", "blessed_new_sites"))
        widened = {"sites": ["a"], "exclusions": ["x/*"],
                   "recorded_at": NOW + 1}
        self.assertEqual(validate_baseline_transition(old, widened)["reason"],
                         "exclusion_widening")


if __name__ == "__main__":
    unittest.main()
