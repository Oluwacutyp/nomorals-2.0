import unittest

from nomorals.agents.discarded_work import (
    check_ratchet,
    make_baseline,
    scan_discarded_work,
    validate_baseline_transition,
)


def scan(src, path="nomorals/x.py", **kw):
    return scan_discarded_work({path: src}, **kw)


POOL = ("from concurrent.futures import ThreadPoolExecutor\n"
        "pool = ThreadPoolExecutor(max_workers=2)\n")


class DiscardedWorkTests(unittest.TestCase):
    def test_seeded_discarded_start_red_joined_green(self):
        bad = scan("import threading\n"
                   "def go():\n"
                   "    threading.Thread(target=save, daemon=True).start()\n")
        self.assertEqual(bad["verdict"], "discarded_work_found")
        self.assertEqual(bad["sites"][0]["kind"], "discarded_thread_start")
        self.assertIn("daemon", bad["sites"][0]["detail"])
        good = scan("import threading\n"
                    "def go():\n"
                    "    t = threading.Thread(target=save)\n"
                    "    t.start()\n    t.join()\n")
        self.assertEqual(good["verdict"], "clean")
        self.assertEqual(good["denominator"]["held_sites"], 1)

    def test_unjoined_and_unstarted(self):
        r = scan("from threading import Thread\n"
                 "def go():\n"
                 "    t = Thread(target=save)\n    t.start()\n"
                 "    u = Thread(target=load)\n")
        kinds = sorted(s["kind"] for s in r["sites"])
        self.assertEqual(kinds, ["unjoined_thread", "unstarted_thread"])

    def test_stored_returned_registered_held(self):
        r = scan("import threading\n"
                 "class S:\n"
                 "    def go(self):\n"
                 "        self._t = threading.Thread(target=save)\n"
                 "        self._t.start()\n"
                 "def make():\n"
                 "    return threading.Thread(target=save)\n"
                 "def reg(registry):\n"
                 "    registry.add(threading.Thread(target=save))\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["denominator"]["held_sites"], 3)

    def test_module_global_held(self):
        r = scan("import threading\n"
                 "_t = threading.Thread(target=save, daemon=True)\n"
                 "_t.start()\n")
        self.assertEqual(r["verdict"], "clean")

    def test_discarded_future_and_unread(self):
        r = scan(POOL + "def go():\n"
                 "    pool.submit(save)\n"
                 "    fut = pool.submit(load)\n")
        kinds = sorted(s["kind"] for s in r["sites"])
        self.assertEqual(kinds, ["discarded_future", "unread_future"])

    def test_future_result_and_callback_held(self):
        r = scan(POOL + "def go():\n"
                 "    fut = pool.submit(save)\n"
                 "    print(fut.result())\n"
                 "    pool.submit(load).add_done_callback(done)\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["denominator"]["callback_observed_sites"], 1)

    def test_executor_map_discarded_and_consumed(self):
        bad = scan(POOL + "def go():\n    pool.map(save, items)\n")
        self.assertEqual(bad["sites"][0]["kind"],
                         "discarded_executor_map")
        good = scan(POOL + "def go():\n"
                    "    return list(pool.map(save, items))\n")
        self.assertEqual(good["verdict"], "clean")

    def test_with_executor_receiver(self):
        r = scan("from concurrent.futures import ThreadPoolExecutor\n"
                 "def go():\n"
                 "    with ThreadPoolExecutor() as pool:\n"
                 "        pool.submit(save)\n")
        self.assertEqual(r["sites"][0]["kind"], "discarded_future")

    def test_unknown_submit_never_guessed(self):
        r = scan("def go(form):\n    form.submit()\n")
        self.assertEqual(r["verdict"], "no_work_sites")
        self.assertEqual(r["denominator"]["unknown_receivers"], 1)
        self.assertEqual(r["sites"], [])

    def test_timer_and_process(self):
        r = scan("import threading, multiprocessing\n"
                 "def go():\n"
                 "    threading.Timer(5, save).start()\n"
                 "    p = multiprocessing.Process(target=work)\n"
                 "    p.start()\n")
        kinds = sorted(s["kind"] for s in r["sites"])
        self.assertEqual(kinds,
                         ["discarded_thread_start", "unjoined_process"])

    def test_thread_subclass(self):
        r = scan("import threading\n"
                 "class Worker(threading.Thread):\n    pass\n"
                 "def go():\n    Worker().start()\n")
        self.assertEqual(r["sites"][0]["kind"], "discarded_thread_start")

    def test_shadowed_constructor_counted(self):
        r = scan("from threading import Thread\n"
                 "def go(Thread):\n    Thread(target=save).start()\n")
        self.assertEqual(r["sites"], [])
        self.assertEqual(r["denominator"]["shadowed_sites"], 1)

    def test_discarded_name_and_bare(self):
        r = scan("import threading\n"
                 "def go():\n"
                 "    _ = threading.Thread(target=save)\n"
                 "    threading.Thread(target=load)\n")
        self.assertEqual(len(r["sites"]), 2)
        self.assertTrue(all(s["kind"] == "discarded_thread"
                            for s in r["sites"]))

    def test_observed_future_still_unread(self):
        r = scan(POOL + "def go():\n"
                 "    fut = pool.submit(save)\n"
                 "    print(fut.done())\n")
        # done() observes but never retrieves the exception.
        self.assertEqual(r["sites"][0]["kind"], "unread_future")

    def test_test_exemption_opt_in(self):
        src = ("import threading\n"
               "def go():\n    threading.Thread(target=save).start()\n")
        r = scan(src, path="tests/test_x.py")
        self.assertEqual(r["denominator"]["test_files_exempt"], 1)
        r2 = scan(src, path="tests/test_x.py", include_tests=True)
        self.assertEqual(r2["verdict"], "discarded_work_found")

    def test_line_move_identity(self):
        a = scan("import threading\ndef go():\n"
                 "    threading.Thread(target=save).start()\n")
        b = scan("\n\n\nimport threading\ndef go():\n"
                 "    threading.Thread(target=save).start()\n")
        self.assertEqual(a["sites"][0]["id"], b["sites"][0]["id"])

    def test_garbage_empty_parse_no_sites(self):
        self.assertEqual(scan_discarded_work("x")["verdict"],
                         "bad_input")
        self.assertEqual(scan_discarded_work({})["verdict"],
                         "no_sources")
        self.assertEqual(scan("def broken(:\n")["verdict"], "unknown")
        self.assertEqual(scan("x = 1\n")["verdict"], "no_work_sites")
        self.assertEqual(
            scan_discarded_work({"nomorals/x.py": "x=1\n"},
                                exclusions="nomorals")["verdict"],
            "bad_input")

    def test_exclusions_unused_all_excluded(self):
        src = ("import threading\n"
               "def go():\n    threading.Thread(target=save).start()\n")
        r = scan_discarded_work({"nomorals/x.py": src},
                                exclusions=("nomorals/x.py", "nope/"))
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["exclusions_unused"], ["nope/"])

    def test_ratchet_falling_total_stale_widening(self):
        src = ("import threading\n"
               "def go():\n"
               "    threading.Thread(target=save).start()\n"
               "    threading.Thread(target=load).start()\n")
        base = make_baseline(scan(src), recorded_at="2026-12-01")
        smaller = ("import threading\n"
                   "def go():\n"
                   "    threading.Thread(target=save).start()\n"
                   "    threading.Thread(target=other).start()\n")
        r = check_ratchet(scan(smaller), base, now="2026-12-26")
        self.assertEqual(r["verdict"], "regression")
        self.assertEqual(len(r["new_sites"]), 1)
        stale = check_ratchet(scan(src), base, now="2027-06-01")
        self.assertEqual(stale["verdict"], "stale_baseline")
        future = check_ratchet(
            scan(src), make_baseline(scan(src),
                                     recorded_at="2027-01-01"),
            now="2026-12-26")
        self.assertEqual(future["verdict"], "future_baseline")
        widened = check_ratchet(
            scan_discarded_work({"nomorals/x.py": src},
                                exclusions=("nomorals/y.py",)),
            base, now="2026-12-26")
        self.assertEqual(widened["verdict"], "exclusion_widening")
        unknown = check_ratchet(scan("def broken(:\n"), base)
        self.assertEqual(unknown["verdict"], "unknown")

    def test_transition_blessing_refused(self):
        src = ("import threading\n"
               "def go():\n    threading.Thread(target=save).start()\n")
        empty = make_baseline(scan("x = 1\n"))
        full = make_baseline(scan(src))
        r = validate_baseline_transition(empty, full)
        self.assertEqual(r["verdict"], "regression")
        self.assertEqual(validate_baseline_transition(full, empty)
                         ["verdict"], "ok")


if __name__ == "__main__":
    unittest.main()
