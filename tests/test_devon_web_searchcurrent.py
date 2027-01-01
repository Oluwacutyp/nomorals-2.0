"""Devon web search current-match identity in both UIs.

Before: the current search match was an index only. Every
transcript rebuild re-ran the search and kept that index, so
a match inserted or removed before the current one (another
device editing a message into/out of the query, deleting a
match, saved/pin filters changing) silently moved the
outline and the "Match n of m" line to a different message,
and Next/Prev then skipped one. After: the current match
follows its entry id across rebuilds; if it is gone, the
nearest surviving neighbour (next, else previous) becomes
current instead of whatever slid into the index.
"""
import pathlib
import re
import shutil
import subprocess
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()


def _extract(source, marker):
    m = re.search(
        r"/\* " + marker + r":start.*?/\* " + marker +
        r":end \*/", source, re.S)
    assert m is not None, marker
    return m.group(0)


class UiLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis_identical_and_node(self):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        block_app = _extract(JS, "searchcurrent")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "searchcurrent")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
const M = ids => ids.map((id, i) => ({index: i, id: id}));
// Match inserted before current: current follows its id.
assert.strictEqual(
  searchCurrentPlan(M(["a","b","c"]), 1,
                    M(["x","a","b","c"])), 2);
// Match removed before current: no silent slide to next.
assert.strictEqual(
  searchCurrentPlan(M(["a","b","c"]), 1,
                    M(["b","c"])), 0);
// Current itself gone: nearest next survivor.
assert.strictEqual(
  searchCurrentPlan(M(["a","b","c","d"]), 1,
                    M(["a","c","d"])), 1);
// Current and everything after gone: previous survivor.
assert.strictEqual(
  searchCurrentPlan(M(["a","b","c"]), 2,
                    M(["a"])), 0);
// All gone / no current / junk stays honest.
assert.strictEqual(
  searchCurrentPlan(M(["a"]), 0, []), -1);
assert.strictEqual(
  searchCurrentPlan(M(["a"]), -1, M(["a"])), -1);
assert.strictEqual(
  searchCurrentPlan(null, 0, M(["a"])), 0);
assert.strictEqual(
  searchCurrentPlan(M(["a"]), 5, M(["a","b"])), 1);
assert.strictEqual(
  searchCurrentPlan("junk", "x", "junk"), -1);
// Id-less (legacy) current: clamped index, never invented.
assert.strictEqual(
  searchCurrentPlan(M([null,"b"]), 0,
                    M([null,"b","c"])), 0);
assert.strictEqual(
  searchCurrentPlan(M(["a",null]), 1,
                    M(["a"])), 0);
// Duplicate ids in new list: first wins.
assert.strictEqual(
  searchCurrentPlan(M(["a","b"]), 1,
                    M(["b","a","b"])), 0);
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_both_uis(self):
        for source in (JS, web_mod._CONSOLE_PAGE):
            self.assertIn("searchCurrentPlan(", source)
            # Rebuild path (jumpFirst false) remaps by identity;
            # typing/filter change still jumps to first match.
            self.assertIn("prevMatches", source)
            self.assertRegex(
                source,
                r"searchCurrentPlan\(prevMatches,\s*prevPos")


if __name__ == "__main__":
    unittest.main()
