import unittest

from nomorals.agents.busy_loop import (
    check_ratchet, make_baseline, scan_busy_loops,
    validate_baseline_transition)


def scan(src, path="nomorals/x.py", **kw):
    return scan_busy_loops({path: src}, **kw)


class BusyLoopTests(unittest.TestCase):
    def test_seeded_spin_red_paced_green(self):
        r = scan("def f(ready):\n    while not ready():\n        pass\n")
        self.assertEqual(r["verdict"], "busy_loop_found")
        self.assertEqual(r["sites"][0]["kind"], "spin_empty")
        r = scan("import time\ndef f(ready):\n    while not ready():\n"
                 "        time.sleep(0.1)\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["denominator"]["paced_loops"], 1)

    def test_busy_poll_break(self):
        r = scan("def f(done):\n    while True:\n        if done():\n"
                 "            break\n")
        self.assertEqual(r["sites"][0]["kind"], "busy_poll")

    def test_flag_attribute_and_name(self):
        r = scan("class C:\n    def f(self):\n        while self.running:\n"
                 "            continue\n")
        self.assertEqual(r["verdict"], "busy_loop_found")
        self.assertEqual(r["sites"][0]["qualname"], "C.f")

    def test_async_spin_named_and_await_paced(self):
        r = scan("async def f(ready):\n    while not ready():\n        pass\n")
        self.assertEqual(r["sites"][0]["detail"], "in_async")
        r = scan("import asyncio\nasync def f(ready):\n"
                 "    while not ready():\n        await asyncio.sleep(0.1)\n")
        self.assertEqual(r["verdict"], "clean")

    def test_zero_sleep_spin(self):
        r = scan("import time\ndef f(ready):\n    while not ready():\n"
                 "        time.sleep(0)\n")
        self.assertEqual(r["sites"][0]["kind"], "zero_sleep_spin")

    def test_work_loop_counted_not_flagged(self):
        r = scan("def f(queue, process):\n    while queue:\n"
                 "        process(queue.pop())\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["denominator"]["work_loops"], 1)

    def test_single_pass_break_not_flagged(self):
        r = scan("def f():\n    while True:\n        break\n")
        self.assertEqual(r["sites"], [])

    def test_wait_join_acquire_pacing(self):
        for src in ("def f(ev):\n    while not ev.is_set():\n        ev.wait(1)\n",
                    "def f(t):\n    while t.is_alive():\n        t.join(1)\n"):
            self.assertEqual(scan(src)["verdict"], "clean", src)

    def test_assign_check_then_break(self):
        r = scan("def f(ready):\n    while True:\n        ok = ready()\n"
                 "        if ok:\n            break\n")
        self.assertEqual(r["sites"][0]["kind"], "busy_poll")

    def test_counter_bounded_counted_work(self):
        r = scan("def f():\n    n = 0\n    while True:\n        n += 1\n"
                 "        if n > 10:\n            break\n")
        self.assertEqual(r["sites"], [])

    def test_test_files_exempt_opt_in(self):
        src = "def f(ready):\n    while not ready():\n        pass\n"
        r = scan(src, path="tests/test_x.py")
        self.assertEqual(r["denominator"]["test_files_exempt"], 1)
        r = scan(src, path="tests/test_x.py", include_tests=True)
        self.assertEqual(r["verdict"], "busy_loop_found")

    def test_line_move_identity(self):
        a = scan("def f(ready):\n    while not ready():\n        pass\n")
        b = scan("\n\n\ndef f(ready):\n    while not ready():\n        pass\n")
        self.assertEqual(a["sites"][0]["id"], b["sites"][0]["id"])

    def test_garbage_empty_parse_no_loops(self):
        self.assertEqual(scan_busy_loops("x")["verdict"], "bad_input")
        self.assertEqual(scan_busy_loops({})["verdict"], "no_sources")
        self.assertEqual(scan("def f(:\n")["verdict"], "unknown")
        self.assertEqual(scan("x = 1\n")["verdict"], "no_loop_sites")

    def test_exclusions_unused_all_excluded(self):
        src = "def f(ready):\n    while not ready():\n        pass\n"
        r = scan(src, exclusions=("nomorals/x.py", "nomorals/y.py"))
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["exclusions_unused"], ["nomorals/y.py"])

    def test_ratchet_falling_total_regression(self):
        old = scan("def f(ready):\n    while not ready():\n        pass\n"
                   "def g(done):\n    while not done():\n        pass\n")
        base = make_baseline(old, recorded_at="2026-12-26T00:00:00+00:00")
        new = scan("def h(ready):\n    while not ready():\n        pass\n")
        r = check_ratchet(new, base, now="2026-12-26")
        self.assertEqual(r["verdict"], "regression")
        self.assertEqual(len(r["new_sites"]), 1)

    def test_stale_future_unknown_ratchet(self):
        s = scan("def f(ready):\n    while not ready():\n        pass\n")
        base = make_baseline(s, recorded_at="2026-01-01T00:00:00+00:00")
        self.assertEqual(check_ratchet(s, base, now="2026-12-26")["verdict"],
                         "stale_baseline")
        base = make_baseline(s, recorded_at="2027-01-01T00:00:00+00:00")
        self.assertEqual(check_ratchet(s, base, now="2026-12-26")["verdict"],
                         "future_baseline")
        self.assertEqual(check_ratchet(scan("def f(:\n"), base,
                                       now="2026-12-26")["verdict"],
                         "unknown")

    def test_transition_blessing_widening_refused(self):
        s = scan("def f(ready):\n    while not ready():\n        pass\n")
        old = make_baseline(scan("x = 1\n"),
                            recorded_at="2026-12-26T00:00:00+00:00")
        new = make_baseline(s, recorded_at="2026-12-26T00:00:00+00:00",
                            exclusions=("nomorals/z.py",))
        r = validate_baseline_transition(old, new)
        self.assertEqual(r["verdict"], "regression")
        self.assertTrue(r["blessed_sites"])
        self.assertEqual(r["widened_exclusions"], ["nomorals/z.py"])


if __name__ == "__main__":
    unittest.main()
