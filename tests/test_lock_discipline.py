import unittest

from nomorals.agents.lock_discipline import (
    check_ratchet,
    make_baseline,
    scan_lock_discipline,
    validate_baseline_transition,
)

HEAD = "import threading\nlock = threading.Lock()\n"


def kinds(src, **kw):
    r = scan_lock_discipline({"nomorals/x.py": src}, **kw)
    return r, [s["kind"] for s in r["sites"]]


class LockDisciplineTests(unittest.TestCase):
    def test_seeded_acquire_without_release_red_with_green(self):
        _, k = kinds(HEAD + "def f():\n    lock.acquire()\n    work()\n")
        self.assertEqual(k, ["acquire_without_release"])
        r, k = kinds(HEAD + "def f():\n    with lock:\n        work()\n")
        self.assertEqual(k, [])
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["with_lock"], 1)

    def test_finally_release_green_happy_path_red(self):
        _, k = kinds(
            HEAD
            + "def f():\n    lock.acquire()\n    try:\n        work()\n    finally:\n        lock.release()\n"
        )
        self.assertEqual(k, [])
        _, k = kinds(HEAD + "def f():\n    lock.acquire()\n    work()\n    lock.release()\n")
        self.assertEqual(k, ["release_not_in_finally"])

    def test_ignored_nonblocking_red_checked_green(self):
        _, k = kinds(
            HEAD
            + "def f():\n    lock.acquire(blocking=False)\n    work()\n    lock.release()\n"
        )
        self.assertIn("ignored_nonblocking_acquire", k)
        r, k = kinds(
            HEAD
            + "def f():\n    if lock.acquire(blocking=False):\n        try:\n            work()\n        finally:\n            lock.release()\n"
        )
        self.assertEqual(k, [])
        self.assertEqual(r["counts"]["checked_nonblocking"], 1)

    def test_timeout_assigned_unread(self):
        _, k = kinds(
            HEAD
            + "def f():\n    got = lock.acquire(timeout=1)\n    work()\n    lock.release()\n"
        )
        self.assertIn("ignored_nonblocking_acquire", k)

    def test_double_acquire_lock_red_rlock_green(self):
        _, k = kinds(
            HEAD
            + "def f():\n    lock.acquire()\n    lock.acquire()\n    lock.release()\n    lock.release()\n"
        )
        self.assertIn("double_acquire_nonreentrant", k)
        src = (
            "import threading\nlock = threading.RLock()\n"
            "def f():\n    lock.acquire()\n    lock.acquire()\n    lock.release()\n    lock.release()\n"
        )
        _, k = kinds(src)
        self.assertNotIn("double_acquire_nonreentrant", k)

    def test_release_without_acquire(self):
        _, k = kinds(HEAD + "def f():\n    lock.release()\n")
        self.assertEqual(k, ["release_without_acquire"])

    def test_conditional_release(self):
        _, k = kinds(
            HEAD
            + "def f(ok):\n    lock.acquire()\n    if ok:\n        lock.release()\n"
        )
        self.assertEqual(k, ["conditional_release"])

    def test_cross_method_pair_counted(self):
        src = (
            "import threading\nclass C:\n    def __init__(self):\n"
            "        self._lock = threading.Lock()\n"
            "    def open(self):\n        self._lock.acquire()\n"
            "    def close(self):\n        self._lock.release()\n"
        )
        r, k = kinds(src)
        self.assertEqual(k, [])
        self.assertGreaterEqual(r["counts"]["cross_method_pair"], 1)

    def test_alias_and_asyncio(self):
        src = (
            "from threading import Lock\nimport asyncio\n"
            "a = Lock()\nb = asyncio.Lock()\n"
            "def f():\n    a.acquire()\n"
            "async def g():\n    async with b:\n        work()\n"
        )
        r, k = kinds(src)
        self.assertEqual(k, ["acquire_without_release"])
        self.assertEqual(r["counts"]["with_lock"], 1)

    def test_unknown_receiver_never_guessed(self):
        r, k = kinds("def f(self):\n    self._lock.acquire()\n")
        self.assertEqual(k, [])
        self.assertEqual(r["counts"]["unknown_receiver"], 1)
        self.assertEqual(r["verdict"], "no_lock_sites")

    def test_shadowed_root_not_trusted(self):
        src = "import threading\nthreading = make_fake()\nlock = threading.Lock()\ndef f():\n    lock.acquire()\n"
        r, k = kinds(src)
        self.assertEqual(k, [])
        self.assertEqual(r["counts"]["shadowed"], 1)

    def test_semaphore_release_without_acquire_named(self):
        src = "import threading\nsem = threading.Semaphore(2)\ndef f():\n    sem.release()\n"
        r, k = kinds(src)
        self.assertEqual(k, ["release_without_acquire"])
        self.assertIn("semaphore", r["sites"][0]["detail"])

    def test_test_exemption_opt_in(self):
        src = HEAD + "def f():\n    lock.acquire()\n"
        r = scan_lock_discipline({"tests/test_x.py": src})
        self.assertEqual(r["sites"], [])
        self.assertEqual(r["counts"]["test_files_exempt"], 1)
        r = scan_lock_discipline({"tests/test_x.py": src}, include_tests=True)
        self.assertEqual(len(r["sites"]), 1)

    def test_line_move_identity_stable(self):
        a, _ = kinds(HEAD + "def f():\n    lock.acquire()\n")
        b, _ = kinds(HEAD + "\n\n\ndef f():\n    lock.acquire()\n")
        self.assertEqual(a["sites"][0]["id"], b["sites"][0]["id"])

    def test_garbage_empty_parse(self):
        self.assertEqual(scan_lock_discipline("nope")["verdict"], "bad_input")
        self.assertEqual(scan_lock_discipline({})["verdict"], "no_sources")
        r = scan_lock_discipline({"nomorals/x.py": "def f(:"})
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["parse_errors"], ["nomorals/x.py"])

    def test_exclusions_unused_all_excluded(self):
        src = HEAD + "def f():\n    lock.acquire()\n"
        r = scan_lock_discipline(
            {"nomorals/x.py": src}, exclusions=["nomorals/x.py", "nomorals/y.py"]
        )
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unused_exclusions"], ["nomorals/y.py"])

    def test_ratchet_new_site_despite_falling_total(self):
        base_src = HEAD + "def f():\n    lock.acquire()\ndef g():\n    lock.acquire()\n"
        base = make_baseline(scan_lock_discipline({"nomorals/x.py": base_src}), recorded_at=100.0)
        new_src = HEAD + "def h():\n    lock.acquire()\n"
        r = check_ratchet(
            scan_lock_discipline({"nomorals/x.py": new_src}), base, now_s=200.0
        )
        self.assertEqual(r["verdict"], "regression")
        self.assertEqual(len(r["new_sites"]), 1)

    def test_ratchet_stale_future_unknown(self):
        scan = scan_lock_discipline({"nomorals/x.py": HEAD + "def f():\n    with lock:\n        work()\n"})
        base = make_baseline(scan, recorded_at=100.0)
        self.assertEqual(check_ratchet(scan, base, now_s=100.0 + 31 * 24 * 3600)["verdict"], "stale_baseline")
        self.assertEqual(check_ratchet(scan, base, now_s=50.0)["verdict"], "stale_baseline")
        bad = scan_lock_discipline({"nomorals/x.py": "def f(:"})
        self.assertEqual(check_ratchet(bad, base, now_s=200.0)["verdict"], "unknown")

    def test_transition_tighten_only(self):
        old = {"sites": ["a"], "exclusions": [], "recorded_at": 1}
        self.assertEqual(validate_baseline_transition(old, {"sites": [], "exclusions": []})["verdict"], "pass")
        self.assertEqual(validate_baseline_transition(old, {"sites": ["a", "b"], "exclusions": []})["verdict"], "regression")
        self.assertEqual(validate_baseline_transition(old, {"sites": ["a"], "exclusions": ["x"]})["verdict"], "regression")


if __name__ == "__main__":
    unittest.main()
