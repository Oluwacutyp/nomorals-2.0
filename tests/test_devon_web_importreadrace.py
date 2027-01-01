"""Devon web import-preview file-read race.

Before: picking an export file started an async read with
no generation guard, so a slow earlier pick settling after
a newer pick replaced the preview with the wrong export
(and cleared the search typed for the newer one), a read
settling after the user closed the preview reopened it
against that explicit close, and a stale parse/read error
toasted over the newer preview. After: every pick and
every close bumps a read generation; only the latest
generation may settle into the preview, the search box,
or an error note.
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
        block_app = _extract(JS, "importread")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "importread")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
// First pick starts generation 1 and may settle.
let gen = importReadBeginPlan(0);
assert.strictEqual(gen, 1);
assert.strictEqual(importReadSettlePlan(gen, gen).apply,
  true);
// A newer pick supersedes the slow earlier read: the
// earlier settle must not touch preview/search/error.
let newer = importReadBeginPlan(gen);
assert.strictEqual(newer, 2);
assert.strictEqual(importReadSettlePlan(newer, gen).apply,
  false);
assert.strictEqual(importReadSettlePlan(newer, newer).apply,
  true);
// Closing the preview invalidates a read still in flight:
// its settle cannot reopen what the user just closed.
let closed = importReadClosePlan(newer);
assert.strictEqual(closed, 3);
assert.strictEqual(importReadSettlePlan(closed, newer).apply,
  false);
// A pick after the close is a fresh latest generation.
let again = importReadBeginPlan(closed);
assert.strictEqual(importReadSettlePlan(again, again).apply,
  true);
assert.strictEqual(importReadSettlePlan(again, newer).apply,
  false);
// Junk generations never apply and never wedge the next
// pick: begin/close always yield a usable positive gen.
for (const junk of [null, undefined, 0, -3, 1.5, "2", {}]) {
  const g = importReadBeginPlan(junk);
  assert.ok(Number.isInteger(g) && g > 0, String(junk));
  assert.strictEqual(importReadSettlePlan(g, junk).apply,
    false);
  assert.strictEqual(importReadSettlePlan(junk, g).apply,
    false);
}
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_both_uis(self):
        for source in (JS, web_mod._CONSOLE_PAGE):
            # Pick and close both move the generation; the
            # read settle (success and failure) is guarded.
            self.assertGreaterEqual(
                source.count("importReadBeginPlan("), 2)
            self.assertGreaterEqual(
                source.count("importReadClosePlan("), 2)
            self.assertGreaterEqual(
                source.count("importReadSettlePlan("), 3)


if __name__ == "__main__":
    unittest.main()
