"""Seed-fault tests for the unsorted-order ratchet (Workshop 45)."""

import unittest

from nomorals.agents.unsorted_order import (
    check_ratchet,
    scan_sources,
    validate_baseline_transition,
)


def scan(src, **kw):
    return scan_sources({"pkg/mod.py": src}, **kw)


def kinds(result):
    return [f["kind"] for f in result["findings"]]


class UnsortedOrderTests(unittest.TestCase):
    def test_seeded_listdir_iteration_red_sorted_green(self):
        red = scan(
            "import os\n"
            "def names(p):\n"
            "    out = []\n"
            "    for name in os.listdir(p):\n"
            "        out.append(name)\n"
            "    return out\n")
        self.assertEqual(kinds(red), ["unsorted_iteration"])
        green = scan(
            "import os\n"
            "def names(p):\n"
            "    out = []\n"
            "    for name in sorted(os.listdir(p)):\n"
            "        out.append(name)\n"
            "    return out\n")
        self.assertEqual(green["findings"], [])
        self.assertGreaterEqual(green["denominator"]["safe_counted"], 1)

    def test_bound_name_uses_and_sort_cure(self):
        red = scan(
            "import os\n"
            "def first(p):\n"
            "    names = os.listdir(p)\n"
            "    return names[0]\n")
        self.assertEqual(kinds(red), ["unsorted_pick_first"])
        green = scan(
            "import os\n"
            "def first(p):\n"
            "    names = os.listdir(p)\n"
            "    names.sort()\n"
            "    return names[0]\n")
        self.assertEqual(green["findings"], [])
        self.assertGreaterEqual(green["denominator"]["safe_counted"], 1)

    def test_returned_and_materialised(self):
        red = scan(
            "import glob\n"
            "def files(p):\n"
            "    return glob.glob(p)\n")
        self.assertEqual(kinds(red), ["unsorted_returned"])
        mat = scan(
            "import os\n"
            "def files(p):\n"
            "    return list(os.scandir(p))\n")
        self.assertEqual(kinds(mat), ["unsorted_returned"])
        starred = scan(
            "def f():\n"
            "    return [*{'b', 'a'}]\n")
        self.assertEqual(kinds(starred), ["unsorted_materialised"])

    def test_joined_and_next_iter(self):
        joined = scan(
            "import os\n"
            "def label(p):\n"
            "    return ', '.join(os.listdir(p))\n")
        self.assertEqual(kinds(joined), ["unsorted_joined"])
        picked = scan(
            "def pick():\n"
            "    return next(iter({'b', 'a'}))\n")
        self.assertEqual(kinds(picked), ["unsorted_pick_first"])

    def test_set_iteration_and_order_insensitive_body(self):
        red = scan(
            "def show(tags):\n"
            "    out = []\n"
            "    for tag in set(tags):\n"
            "        out.append(tag)\n"
            "    return out\n")
        self.assertEqual(kinds(red), ["unsorted_iteration"])
        green = scan(
            "import os\n"
            "def collect(p):\n"
            "    seen = set()\n"
            "    for name in os.listdir(p):\n"
            "        seen.add(name)\n"
            "    return seen\n")
        self.assertEqual(green["findings"], [])
        self.assertGreaterEqual(green["denominator"]["safe_counted"], 1)

    def test_safe_consumers_counted(self):
        result = scan(
            "import os\n"
            "def check(p):\n"
            "    if 'x' in os.listdir(p):\n"
            "        return len(os.listdir(p)) + len(set(os.listdir(p)))\n"
            "    return 0\n")
        self.assertEqual(result["findings"], [])
        self.assertGreaterEqual(result["denominator"]["safe_counted"], 3)

    def test_path_provenance(self):
        red = scan(
            "from pathlib import Path\n"
            "def files(p):\n"
            "    root = Path(p)\n"
            "    return [str(x) for x in root.rglob('*.py')]\n")
        self.assertEqual(kinds(red), ["unsorted_materialised"])
        annotated = scan(
            "from pathlib import Path\n"
            "def files(root: Path):\n"
            "    return list(root.iterdir())\n")
        self.assertEqual(kinds(annotated), ["unsorted_returned"])

    def test_unknown_receiver_never_guessed(self):
        result = scan(
            "def files(root):\n"
            "    return list(root.iterdir())\n")
        self.assertEqual(result["findings"], [])
        self.assertGreaterEqual(result["denominator"]["unknown_counted"], 1)

    def test_from_import_and_alias(self):
        red = scan(
            "from os import listdir\n"
            "def files(p):\n"
            "    return listdir(p)\n")
        self.assertEqual(kinds(red), ["unsorted_returned"])
        alias = scan(
            "import os as operating_system\n"
            "def files(p):\n"
            "    return operating_system.listdir(p)\n")
        self.assertEqual(kinds(alias), ["unsorted_returned"])

    def test_shadowed_sorted_unknown_not_safe(self):
        result = scan(
            "import os\n"
            "def sorted(items):\n"
            "    return items\n"
            "def files(p):\n"
            "    return sorted(os.listdir(p))\n")
        self.assertEqual(result["findings"], [])
        self.assertGreaterEqual(result["denominator"]["unknown_counted"], 1)
        self.assertEqual(result["denominator"]["safe_counted"], 0)

    def test_unknown_callable_and_store_counted(self):
        result = scan(
            "import os\n"
            "def files(p, sink):\n"
            "    sink(os.listdir(p))\n"
            "    box = {}\n"
            "    box['names'] = os.listdir(p)\n")
        self.assertEqual(result["findings"], [])
        self.assertGreaterEqual(result["denominator"]["unknown_counted"], 2)

    def test_comprehension_fates(self):
        listed = scan(
            "import os\n"
            "def files(p):\n"
            "    return [n.upper() for n in os.listdir(p)]\n")
        self.assertEqual(kinds(listed), ["unsorted_materialised"])
        as_set = scan(
            "import os\n"
            "def files(p):\n"
            "    return {n.upper() for n in os.listdir(p)}\n")
        self.assertEqual(as_set["findings"], [])
        self.assertGreaterEqual(as_set["denominator"]["safe_counted"], 1)

    def test_alias_binding(self):
        red = scan(
            "import os\n"
            "def files(p):\n"
            "    names = os.listdir(p)\n"
            "    alias = names\n"
            "    return alias\n")
        self.assertEqual(kinds(red), ["unsorted_returned"])
        self.assertEqual(red["findings"][0]["name"], "alias")

    def test_rebinding_conflict_unknown(self):
        result = scan(
            "import os\n"
            "def files(p, flag):\n"
            "    names = os.listdir(p)\n"
            "    names = ['fixed']\n"
            "    return names\n")
        self.assertEqual(result["findings"], [])

    def test_lambda_capture_unknown(self):
        result = scan(
            "import os\n"
            "def make(p):\n"
            "    return lambda: os.listdir(p)\n")
        self.assertEqual(result["findings"], [])
        self.assertGreaterEqual(result["denominator"]["unknown_counted"], 1)

    def test_enumerate_passthrough_and_stored_unknown(self):
        red = scan(
            "import os\n"
            "def files(p):\n"
            "    out = []\n"
            "    for i, name in enumerate(os.listdir(p)):\n"
            "        out.append(name)\n"
            "    return out\n")
        self.assertEqual(kinds(red), ["unsorted_iteration"])
        stored = scan(
            "import os\n"
            "class Cache:\n"
            "    names = os.listdir('.')\n")
        self.assertEqual(stored["findings"], [])
        self.assertGreaterEqual(stored["denominator"]["unknown_counted"], 1)
        self.assertNotEqual(stored["status"], "no_order_sites")

    def test_test_files_exempt_opt_in(self):
        src = ("import os\n"
               "def test_files(p):\n"
               "    return os.listdir(p)\n")
        exempt = scan_sources({"tests/test_mod.py": src})
        self.assertEqual(exempt["status"], "unknown")
        self.assertEqual(exempt["denominator"]["files_exempt"], 1)
        included = scan_sources({"tests/test_mod.py": src}, include_tests=True)
        self.assertEqual(kinds(included), ["unsorted_returned"])

    def test_identity_stable_across_line_moves(self):
        src = ("import os\n"
               "def files(p):\n"
               "    return os.listdir(p)\n")
        moved = "\n\n\n" + src
        a = scan(src)["findings"][0]["identity"]
        b = scan(moved)["findings"][0]["identity"]
        self.assertEqual(a, b)

    def test_garbage_empty_parse_no_sites(self):
        self.assertEqual(scan_sources("nope")["status"], "bad_input")
        self.assertEqual(scan_sources({"a.py": 3})["status"], "bad_input")
        self.assertEqual(scan_sources({})["status"], "no_sources")
        self.assertEqual(scan("def f(:\n")["status"], "unknown")
        self.assertEqual(scan("x = 1\n")["status"], "no_order_sites")

    def test_exclusions_counted_unused_named(self):
        src = ("import os\n"
               "def files(p):\n"
               "    return os.listdir(p)\n")
        identity = scan(src)["findings"][0]["identity"]
        result = scan(src, exclusions=[identity, "pkg/mod.py|nope|x|y"])
        self.assertEqual(result["findings"], [])
        self.assertEqual(result["denominator"]["excluded_counted"], 1)
        self.assertEqual(result["unused_exclusions"], ["pkg/mod.py|nope|x|y"])

    def test_ratchet_falling_total_still_regresses(self):
        old = scan(
            "import os\n"
            "def a(p):\n"
            "    return os.listdir(p)\n"
            "def b(p):\n"
            "    return os.listdir(p)\n")
        baseline = {"version": 1,
                    "sites": [f["identity"] for f in old["findings"]]}
        new = scan(
            "import os\n"
            "def a(p):\n"
            "    return sorted(os.listdir(p))\n"
            "def c(p):\n"
            "    return os.listdir(p)\n")
        verdict = check_ratchet(new, baseline)
        self.assertEqual(verdict["status"], "regressed")
        self.assertEqual(len(verdict["new_sites"]), 1)
        self.assertEqual(len(verdict["stale_baseline"]), 2)

    def test_ratchet_stale_future_unknown_widening(self):
        result = scan("x = 1\n")
        ok = check_ratchet(result, {"version": 1, "sites": ["old|site"]})
        self.assertEqual(ok["status"], "ok")
        self.assertEqual(ok["stale_baseline"], ["old|site"])
        future = check_ratchet(result, {"version": 99, "sites": []})
        self.assertEqual(future["status"], "future_baseline")
        unknown = check_ratchet(scan("def f(:\n"), {"version": 1, "sites": []})
        self.assertEqual(unknown["status"], "unknown")
        widened = validate_baseline_transition(
            {"version": 1, "sites": ["a"]},
            {"version": 1, "sites": ["a", "b"]})
        self.assertEqual(widened["status"], "widening_refused")
        tightened = validate_baseline_transition(
            {"version": 1, "sites": ["a", "b"]},
            {"version": 1, "sites": ["a"]})
        self.assertEqual(tightened["status"], "ok")
        self.assertEqual(tightened["removed"], ["b"])


if __name__ == "__main__":
    unittest.main()
