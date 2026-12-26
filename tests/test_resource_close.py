import unittest

from nomorals.agents.resource_close import (
    check_ratchet,
    make_baseline,
    scan_resource_close,
    validate_baseline_transition,
)


def scan(src, path="nomorals/x.py", **kw):
    return scan_resource_close({path: src}, **kw)


def kinds(result):
    return [s["kind"] for s in result["sites"]]


class ResourceCloseTests(unittest.TestCase):
    def test_seeded_never_closed_red_with_green(self):
        red = scan("def f(p):\n    fh = open(p)\n    return fh.read()\n")
        # return of fh.read() is not a transfer of fh itself
        self.assertEqual(kinds(red), ["never_closed"])
        green = scan("def f(p):\n    with open(p) as fh:\n        return fh.read()\n")
        self.assertEqual(green["verdict"], "clean")
        self.assertEqual(green["counts"]["with_resource"], 1)

    def test_finally_green_happy_path_red(self):
        green = scan(
            "def f(p):\n    fh = open(p)\n    try:\n        return fh.read()\n"
            "    finally:\n        fh.close()\n"
        )
        self.assertEqual(green["verdict"], "clean")
        self.assertEqual(green["counts"]["finally_close"], 1)
        red = scan("def f(p):\n    fh = open(p)\n    data = fh.read()\n    fh.close()\n    return data\n")
        self.assertEqual(kinds(red), ["close_not_in_finally"])

    def test_conditional_close(self):
        red = scan(
            "def f(p, ok):\n    fh = open(p)\n    if ok:\n        fh.close()\n"
        )
        self.assertEqual(kinds(red), ["conditional_close"])

    def test_discarded_and_chained(self):
        red = scan("def f(p):\n    open(p)\n")
        self.assertEqual(kinds(red), ["discarded_resource"])
        chained = scan("def f(p):\n    return open(p).read()\n")
        self.assertEqual(kinds(chained), ["chained_unclosed"])

    def test_returned_and_handed_off_counted(self):
        ret = scan("def f(p):\n    fh = open(p)\n    return fh\n")
        self.assertEqual(ret["verdict"], "clean")
        hand = scan("def f(p, sink):\n    fh = open(p)\n    sink(fh)\n")
        self.assertEqual(hand["verdict"], "clean")
        self.assertEqual(hand["counts"]["handed_off"], 1)
        direct = scan("def f(p, sink):\n    sink(open(p))\n")
        self.assertEqual(direct["verdict"], "clean")

    def test_stored_attribute_cross_method(self):
        src = (
            "import sqlite3\n"
            "class S:\n"
            "    def __init__(self, db):\n        self._conn = sqlite3.connect(db)\n"
            "    def close(self):\n        self._conn.close()\n"
        )
        result = scan(src)
        self.assertEqual(result["verdict"], "clean")
        self.assertEqual(result["counts"]["cross_method_close"], 1)
        stored = scan(
            "import sqlite3\nclass S:\n"
            "    def __init__(self, db):\n        self._conn = sqlite3.connect(db)\n"
        )
        self.assertEqual(stored["counts"]["stored_attribute"], 1)

    def test_socket_and_sqlite_never_closed(self):
        sock = scan("import socket\ndef f():\n    s = socket.socket()\n    s.connect(('h', 1))\n")
        self.assertEqual(kinds(sock), ["never_closed"])
        db = scan("from sqlite3 import connect\ndef f(d):\n    conn = connect(d)\n    conn.execute('select 1')\n")
        self.assertEqual(kinds(db), ["never_closed"])

    def test_process_never_waited_and_finally_wait(self):
        red = scan("import subprocess\ndef f():\n    proc = subprocess.Popen(['ls'])\n    print(proc.pid)\n")
        self.assertEqual(kinds(red), ["process_never_waited"])
        green = scan(
            "import subprocess\ndef f():\n    proc = subprocess.Popen(['ls'])\n"
            "    try:\n        proc.communicate()\n    finally:\n        proc.wait()\n"
        )
        self.assertEqual(green["verdict"], "clean")
        happy = scan(
            "import subprocess\ndef f():\n    proc = subprocess.Popen(['ls'])\n    proc.wait()\n"
        )
        self.assertEqual(kinds(happy), ["wait_not_in_finally"])

    def test_reassigned_before_close(self):
        red = scan(
            "def f(a, b):\n    fh = open(a)\n    fh = open(b)\n"
            "    try:\n        return fh.read()\n    finally:\n        fh.close()\n"
        )
        self.assertEqual(kinds(red), ["reassigned_before_close"])

    def test_shadowed_open_not_trusted(self):
        src = "def open(p):\n    return p\ndef f(p):\n    fh = open(p)\n    return fh\n"
        result = scan(src)
        self.assertEqual(result["sites"], [])
        self.assertGreaterEqual(result["counts"]["shadowed"], 1)
        param = scan("def f(open, p):\n    fh = open(p)\n    return fh.read()\n")
        self.assertEqual(param["sites"], [])

    def test_unknown_receiver_counted_never_guessed(self):
        result = scan("def f(conn):\n    conn.close()\n    return 1\n")
        self.assertEqual(result["sites"], [])
        self.assertEqual(result["counts"]["unknown_receiver"], 1)
        self.assertEqual(result["verdict"], "no_resource_sites")

    def test_path_open_and_archive(self):
        red = scan("from pathlib import Path\ndef f(p):\n    fh = Path(p).open()\n    return fh.read()\n")
        self.assertEqual(kinds(red), ["never_closed"])
        arc = scan("import zipfile\ndef f(p):\n    z = zipfile.ZipFile(p)\n    return z.namelist()\n")
        self.assertEqual(kinds(arc), ["never_closed"])

    def test_test_exemption_opt_in(self):
        src = "def f(p):\n    fh = open(p)\n    return fh.read()\n"
        exempt = scan(src, path="tests/test_x.py")
        self.assertEqual(exempt["counts"]["test_files_exempt"], 1)
        included = scan(src, path="tests/test_x.py", include_tests=True)
        self.assertEqual(kinds(included), ["never_closed"])

    def test_identity_stable_across_line_moves(self):
        a = scan("def f(p):\n    fh = open(p)\n    return fh.read()\n")
        b = scan("\n\n\ndef f(p):\n    fh = open(p)\n    return fh.read()\n")
        self.assertEqual(a["sites"][0]["id"], b["sites"][0]["id"])

    def test_garbage_empty_parse_no_sites(self):
        self.assertEqual(scan_resource_close("nope")["verdict"], "bad_input")
        self.assertEqual(scan_resource_close({})["verdict"], "no_sources")
        self.assertEqual(scan("def f(:\n")["verdict"], "unknown")
        self.assertEqual(scan("x = 1\n")["verdict"], "no_resource_sites")

    def test_exclusions_counted_unused_named(self):
        src = "def f(p):\n    fh = open(p)\n    return fh.read()\n"
        result = scan(src, exclusions=["nomorals/x.py", "nomorals/unused.py"])
        self.assertEqual(result["verdict"], "unknown")
        self.assertEqual(result["counts"]["excluded_files"], 1)
        self.assertEqual(result["unused_exclusions"], ["nomorals/unused.py"])

    def test_ratchet_falling_total_regression(self):
        base_scan = scan(
            "def f(p):\n    fh = open(p)\n    return fh.read()\n"
            "def g(p):\n    fh = open(p)\n    return fh.read()\n"
        )
        baseline = make_baseline(base_scan, recorded_at=1000.0)
        moved = scan(
            "def f(p):\n    with open(p) as fh:\n        return fh.read()\n"
            "def h(p):\n    fh = open(p)\n    return fh.read()\n"
        )
        verdict = check_ratchet(moved, baseline, now_s=2000.0)
        self.assertEqual(verdict["verdict"], "regression")
        same = check_ratchet(base_scan, baseline, now_s=2000.0)
        self.assertEqual(same["verdict"], "pass")

    def test_ratchet_stale_future_unknown(self):
        base_scan = scan("def f(p):\n    fh = open(p)\n    return fh.read()\n")
        baseline = make_baseline(base_scan, recorded_at=1000.0)
        self.assertEqual(
            check_ratchet(base_scan, baseline, now_s=1000.0 + 31 * 24 * 3600)["verdict"],
            "stale_baseline",
        )
        self.assertEqual(
            check_ratchet(base_scan, baseline, now_s=500.0)["verdict"], "stale_baseline"
        )
        unknown = scan("def f(:\n")
        self.assertEqual(check_ratchet(unknown, baseline, now_s=2000.0)["verdict"], "unknown")

    def test_baseline_transition_tighten_only(self):
        old = {"sites": ["a"], "exclusions": []}
        self.assertEqual(
            validate_baseline_transition(old, {"sites": [], "exclusions": []})["verdict"],
            "pass",
        )
        self.assertEqual(
            validate_baseline_transition(old, {"sites": ["a", "b"], "exclusions": []})["verdict"],
            "regression",
        )
        self.assertEqual(
            validate_baseline_transition(old, {"sites": ["a"], "exclusions": ["x.py"]})["verdict"],
            "regression",
        )


if __name__ == "__main__":
    unittest.main()
