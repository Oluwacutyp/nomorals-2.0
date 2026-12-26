import unittest

from nomorals.agents.orphan_tasks import (
    check_ratchet,
    make_baseline,
    scan_orphan_tasks,
    validate_baseline_transition,
)

NOW = 1_800_000_000.0


def scan(src, path="nomorals/x.py", **kw):
    return scan_orphan_tasks({path: src}, **kw)


class OrphanTaskTests(unittest.TestCase):
    def test_seeded_discarded_red_referenced_green(self):
        red = scan("import asyncio\nasync def f():\n"
                   "    asyncio.create_task(work())\n")
        self.assertEqual(red["verdict"], "orphan_found")
        self.assertEqual(red["orphans"][0]["reason"], "discarded")
        green = scan("import asyncio\nasync def f(tasks):\n"
                     "    tasks.add(asyncio.create_task(work()))\n")
        self.assertEqual(green["verdict"], "clean")
        self.assertEqual(green["counts"]["referenced"], 1)

    def test_assigned_never_read_and_read_name(self):
        red = scan("import asyncio\nasync def f():\n"
                   "    t = asyncio.create_task(work())\n"
                   "    return 1\n")
        self.assertEqual(red["orphans"][0]["reason"],
                         "assigned_never_read")
        green = scan("import asyncio\nasync def f():\n"
                     "    t = asyncio.create_task(work())\n"
                     "    return await t\n")
        self.assertEqual(green["verdict"], "clean")

    def test_discarded_name_and_callback_only(self):
        r = scan("import asyncio\nasync def f():\n"
                 "    _ = asyncio.create_task(a())\n"
                 "    asyncio.create_task(b()).add_done_callback(log)\n")
        reasons = [o["reason"] for o in r["orphans"]]
        self.assertEqual(reasons, ["discarded_name",
                                   "callback_only_no_reference"])

    def test_alias_from_import_and_task_ctor(self):
        r = scan("import asyncio as aio\n"
                 "from asyncio import ensure_future\n"
                 "async def f():\n"
                 "    aio.create_task(a())\n"
                 "    ensure_future(b())\n"
                 "    aio.Task(c())\n")
        self.assertEqual(r["counts"]["orphans"], 3)
        self.assertEqual([o["kind"] for o in r["orphans"]],
                         ["create_task", "ensure_future", "Task"])

    def test_loop_receiver_and_unknown_receiver(self):
        r = scan("async def f(self, scheduler):\n"
                 "    self._loop.create_task(a())\n"
                 "    scheduler.create_task(b())\n")
        self.assertEqual(r["counts"]["orphans"], 1)
        self.assertEqual(r["orphans"][0]["resolution"],
                         "loop_receiver_name")
        self.assertEqual(r["counts"]["unknown_receivers"], 1)

    def test_shadowed_asyncio_skipped_counted(self):
        r = scan("import asyncio\nasync def f(asyncio):\n"
                 "    asyncio.create_task(a())\n")
        self.assertEqual(r["counts"]["shadowed_skipped"], 1)
        self.assertEqual(r["verdict"], "no_task_sites")

    def test_returned_awaited_stored_referenced(self):
        r = scan("import asyncio\nasync def f(self):\n"
                 "    self.task = asyncio.create_task(a())\n"
                 "    await asyncio.create_task(b())\n"
                 "    return asyncio.create_task(c())\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["referenced"], 3)

    def test_immediate_cancel_counted_not_flagged(self):
        r = scan("import asyncio\nasync def f():\n"
                 "    asyncio.create_task(a()).cancel()\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["immediate_cancel"], 1)

    def test_garbage_empty_parse_all_excluded(self):
        self.assertEqual(scan_orphan_tasks("nope")["verdict"],
                         "bad_input")
        self.assertEqual(scan_orphan_tasks({})["verdict"], "no_sources")
        self.assertEqual(scan("def broken(:\n")["verdict"], "unknown")
        r = scan_orphan_tasks(
            {"nomorals/x.py": "import asyncio\nasyncio.create_task(a())\n"},
            exclusions=["nomorals/"])
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["counts"]["files_excluded"], 1)
        bad = scan_orphan_tasks({"a.py": "x=1\n"}, exclusions="a.py")
        self.assertEqual(bad["verdict"], "bad_input")
        self.assertEqual(bad["field"], "exclusions")

    def test_exclusions_counted_unused_named(self):
        r = scan_orphan_tasks(
            {"nomorals/x.py": "import asyncio\nasyncio.create_task(a())\n",
             "nomorals/y.py": "import asyncio\nasyncio.create_task(b())\n"},
            exclusions=["nomorals/x.py", "nomorals/zzz.py"])
        self.assertEqual(r["excluded"], ["nomorals/x.py"])
        self.assertEqual(r["unused_exclusions"], ["nomorals/zzz.py"])
        self.assertEqual(r["counts"]["orphans"], 1)

    def test_identity_stable_across_line_moves(self):
        a = scan("import asyncio\nasync def f():\n"
                 "    asyncio.create_task(a())\n")
        b = scan("\n\n\nimport asyncio\nasync def f():\n"
                 "    asyncio.create_task(a())\n")
        self.assertEqual(a["orphans"][0]["id"], b["orphans"][0]["id"])

    def test_ratchet_new_site_despite_falling_total(self):
        base_src = ("import asyncio\nasync def f():\n"
                    "    asyncio.create_task(a())\n"
                    "    asyncio.create_task(b())\n")
        baseline = make_baseline(scan(base_src), NOW - 10)
        moved = scan("import asyncio\nasync def g():\n"
                     "    asyncio.create_task(a())\n")
        r = check_ratchet(moved, baseline, NOW)
        self.assertEqual(r["verdict"], "regression")
        self.assertEqual(len(r["new_sites"]), 1)
        ok = check_ratchet(scan(base_src), baseline, NOW)
        self.assertEqual(ok["verdict"], "ok")

    def test_ratchet_stale_future_widening_unknown(self):
        s = scan("import asyncio\nasyncio.create_task(a())\n")
        stale = make_baseline(s, NOW - 91 * 24 * 3600)
        self.assertEqual(check_ratchet(s, stale, NOW)["verdict"],
                         "stale_baseline")
        future = make_baseline(s, NOW + 10)
        self.assertEqual(check_ratchet(s, future, NOW)["verdict"],
                         "stale_baseline")
        widened = scan_orphan_tasks(
            {"nomorals/x.py": "import asyncio\nasyncio.create_task(a())\n",
             "nomorals/y.py": "x = 1\n"},
            exclusions=["nomorals/y.py"])
        base = make_baseline(s, NOW - 10)
        r = check_ratchet(widened, base, NOW)
        self.assertEqual(r["verdict"], "regression")
        self.assertEqual(r["widened_exclusions"], ["nomorals/y.py"])
        unknown = scan("def broken(:\n")
        self.assertEqual(check_ratchet(unknown, base, NOW)["verdict"],
                         "unknown_scan")

    def test_transition_tighten_only(self):
        old = {"sites": ["a.py:f:create_task#0"], "exclusions": [],
               "recorded_at": NOW}
        blessed = {"sites": ["a.py:f:create_task#0",
                             "a.py:g:create_task#0"],
                   "exclusions": [], "recorded_at": NOW}
        self.assertEqual(
            validate_baseline_transition(old, blessed)["verdict"],
            "refused")
        added_excl = {"sites": [], "exclusions": ["a.py"],
                      "recorded_at": NOW}
        self.assertEqual(
            validate_baseline_transition(old, added_excl)["verdict"],
            "refused")
        tightened = {"sites": [], "exclusions": [], "recorded_at": NOW}
        self.assertEqual(
            validate_baseline_transition(old, tightened)["verdict"],
            "ok")

    def test_no_task_sites_never_clean(self):
        r = scan("x = 1\n")
        self.assertEqual(r["verdict"], "no_task_sites")
        self.assertIn("0 task sites", r["denominator"])


if __name__ == "__main__":
    unittest.main()
