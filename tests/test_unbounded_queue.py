import unittest

from nomorals.agents.unbounded_queue import (
    check_ratchet, make_baseline, scan_unbounded_queues,
    validate_baseline_transition)


def scan(src, path="nomorals/x.py", **kw):
    return scan_unbounded_queues({path: src}, **kw)


class UnboundedQueueTests(unittest.TestCase):
    def test_seeded_unbounded_red_bounded_green(self):
        r = scan("import queue\ndef f():\n    return queue.Queue()\n")
        self.assertEqual(r["verdict"], "unbounded_queue_found")
        self.assertEqual(r["sites"][0]["kind"], "unbounded_queue")
        self.assertEqual(r["sites"][0]["detail"],
                         "queue.Queue:maxsize_missing")
        r = scan("import queue\ndef f():\n    return queue.Queue(maxsize=100)\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["denominator"]["bounded_sites"], 1)
        r = scan("import queue\ndef f():\n    return queue.Queue(100)\n")
        self.assertEqual(r["verdict"], "clean")

    def test_zero_negative_none_bounds(self):
        for src, kind, detail in (
                ("import asyncio\nq = asyncio.Queue(maxsize=0)\n",
                 "unbounded_queue", "asyncio.Queue:maxsize_zero"),
                ("import queue\nq = queue.Queue(-1)\n",
                 "unbounded_queue", "queue.Queue:maxsize_negative"),
                ("import queue\nq = queue.Queue(maxsize=None)\n",
                 "invalid_bound", "queue.Queue:maxsize_none"),
                ("import queue\nq = queue.Queue(maxsize=True)\n",
                 "invalid_bound", "queue.Queue:maxsize_bool"),
                ("import queue\nq = queue.Queue(maxsize=1.5)\n",
                 "invalid_bound", "queue.Queue:maxsize_not_an_int")):
            r = scan(src)
            self.assertEqual(r["sites"][0]["kind"], kind, src)
            self.assertEqual(r["sites"][0]["detail"], detail, src)

    def test_asyncio_and_multiprocessing_and_variants(self):
        r = scan("import asyncio\nasync def f():\n    return asyncio.Queue()\n")
        self.assertEqual(r["sites"][0]["detail"],
                         "asyncio.Queue:maxsize_missing")
        r = scan("import multiprocessing\nq = multiprocessing.JoinableQueue()\n")
        self.assertEqual(r["verdict"], "unbounded_queue_found")
        r = scan("import queue\nq = queue.PriorityQueue(maxsize=5)\n"
                 "r = queue.LifoQueue()\n")
        self.assertEqual(r["denominator"]["bounded_sites"], 1)
        self.assertEqual(len(r["sites"]), 1)

    def test_simple_queue_cannot_be_bounded(self):
        r = scan("from queue import SimpleQueue\nq = SimpleQueue()\n")
        self.assertEqual(r["sites"][0]["kind"], "unbounded_simple_queue")
        r = scan("import multiprocessing as mp\nq = mp.SimpleQueue()\n")
        self.assertEqual(r["sites"][0]["kind"], "unbounded_simple_queue")

    def test_deque_maxlen(self):
        r = scan("from collections import deque\nd = deque()\n")
        self.assertEqual(r["sites"][0]["kind"], "unbounded_deque")
        r = scan("from collections import deque\nd = deque(maxlen=None)\n")
        self.assertEqual(r["sites"][0]["detail"],
                         "collections.deque:maxlen_none")
        for src in ("from collections import deque\nd = deque(maxlen=10)\n",
                    "from collections import deque\nd = deque([], 10)\n",
                    "from collections import deque\nd = deque(maxlen=0)\n"):
            self.assertEqual(scan(src)["verdict"], "clean", src)
        r = scan("from collections import deque\nd = deque(maxlen=-1)\n")
        self.assertEqual(r["sites"][0]["kind"], "invalid_bound")

    def test_aliases_and_from_imports(self):
        r = scan("import queue as q\nx = q.Queue()\n")
        self.assertEqual(r["verdict"], "unbounded_queue_found")
        r = scan("from asyncio import Queue as AQ\nx = AQ(maxsize=3)\n")
        self.assertEqual(r["verdict"], "clean")
        r = scan("import asyncio\nx = asyncio.queues.Queue()\n")
        self.assertEqual(r["verdict"], "unbounded_queue_found")

    def test_module_constant_bound_proven_rebound_unknown(self):
        r = scan("import queue\nMAX = 100\nq = queue.Queue(maxsize=MAX)\n")
        self.assertEqual(r["verdict"], "clean")
        r = scan("import queue\nMAX = 0\nq = queue.Queue(maxsize=MAX)\n")
        self.assertEqual(r["verdict"], "unbounded_queue_found")
        r = scan("import queue\nMAX = 100\nMAX = 0\n"
                 "q = queue.Queue(maxsize=MAX)\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_expression_bound_unknown_never_clean(self):
        r = scan("import queue\ndef f(queue_size=100):\n"
                 "    return queue.Queue(maxsize=queue_size)\n")
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["denominator"]["unknown_bound_sites"], 1)
        self.assertEqual(r["unknowns"][0]["detail"],
                         "queue.Queue:maxsize_expression")
        r = scan("import queue\ndef f(**kw):\n    return queue.Queue(**kw)\n")
        self.assertEqual(r["verdict"], "unknown")

    def test_unknown_receiver_and_origin_counted_not_guessed(self):
        r = scan("def f(ctx):\n    return ctx.Queue()\n")
        self.assertEqual(r["verdict"], "no_queue_sites")
        self.assertEqual(r["denominator"]["unknown_receivers"], 1)
        r = scan("q = Queue()\n")
        self.assertEqual(r["denominator"]["unknown_origins"], 1)
        self.assertEqual(r["sites"], [])

    def test_shadowed_root_and_local_definition(self):
        r = scan("import queue\ndef f(queue):\n    return queue.Queue()\n")
        self.assertEqual(r["sites"], [])
        self.assertEqual(r["denominator"]["shadowed_sites"], 1)
        r = scan("class Queue:\n    pass\nq = Queue()\n")
        self.assertEqual(r["sites"], [])
        self.assertEqual(r["denominator"]["shadowed_sites"], 1)
        r = scan("import queue\nqueue = object()\nq = queue.Queue()\n")
        self.assertEqual(r["sites"], [])

    def test_subscripted_constructor_and_qualname(self):
        r = scan("import queue\nclass C:\n    def f(self):\n"
                 "        return queue.Queue[int]()\n")
        self.assertEqual(r["verdict"], "unbounded_queue_found")
        self.assertEqual(r["sites"][0]["qualname"], "C.f")

    def test_test_files_exempt_opt_in(self):
        src = "import queue\nq = queue.Queue()\n"
        r = scan(src, path="tests/test_x.py")
        self.assertEqual(r["denominator"]["test_files_exempt"], 1)
        r = scan(src, path="tests/test_x.py", include_tests=True)
        self.assertEqual(r["verdict"], "unbounded_queue_found")

    def test_line_move_identity(self):
        a = scan("import queue\ndef f():\n    return queue.Queue()\n")
        b = scan("\n\n\nimport queue\ndef f():\n    return queue.Queue()\n")
        self.assertEqual(a["sites"][0]["id"], b["sites"][0]["id"])

    def test_garbage_empty_parse_no_sites(self):
        self.assertEqual(scan_unbounded_queues("x")["verdict"], "bad_input")
        self.assertEqual(scan_unbounded_queues({})["verdict"], "no_sources")
        self.assertEqual(scan("def f(:\n")["verdict"], "unknown")
        self.assertEqual(scan("x = 1\n")["verdict"], "no_queue_sites")
        self.assertEqual(scan_unbounded_queues(
            {"nomorals/x.py": 1})["verdict"], "bad_input")

    def test_exclusions_unused_all_excluded(self):
        src = "import queue\nq = queue.Queue()\n"
        r = scan(src, exclusions=("nomorals/x.py", "nomorals/y.py"))
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["exclusions_unused"], ["nomorals/y.py"])

    def test_ratchet_falling_total_regression(self):
        old = scan("import queue\ndef f():\n    return queue.Queue()\n"
                   "def g():\n    return queue.Queue()\n")
        base = make_baseline(old, recorded_at="2026-12-26T00:00:00+00:00")
        new = scan("import queue\ndef h():\n    return queue.Queue()\n")
        r = check_ratchet(new, base, now="2026-12-26")
        self.assertEqual(r["verdict"], "regression")
        self.assertEqual(len(r["new_sites"]), 1)

    def test_ratchet_exclusion_widening_refused(self):
        src = "import queue\nq = queue.Queue()\n"
        base = make_baseline(scan(src),
                             recorded_at="2026-12-26T00:00:00+00:00")
        widened = scan_unbounded_queues(
            {"nomorals/x.py": src, "nomorals/y.py": src},
            exclusions=("nomorals/y.py",))
        r = check_ratchet(widened, base, now="2026-12-26")
        self.assertEqual(r["verdict"], "exclusion_widening")

    def test_stale_future_unknown_ratchet(self):
        s = scan("import queue\nq = queue.Queue()\n")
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
        s = scan("import queue\nq = queue.Queue()\n")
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
