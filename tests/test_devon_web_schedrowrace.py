"""Devon web scheduled-row reschedule/cancel race.

Before: scheduled rows stayed live while a reschedule or
cancel was in flight. Reschedule then Cancel (or the
reverse) sent both, so server order decided whether the
message still sends; a double-click Cancel sent twice --
the second errored after success, or restored the words
into the composer a second time, duplicating them in the
draft. After: one action per scheduled message in flight;
a second action on the same message is named busy and
never sent, other messages stay live, and settle (success
or failure) frees the row.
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
        block_app = _extract(JS, "schedrow")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "schedrow")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
// First action on a row sends and is tracked.
let begin = schedRowBeginPlan([], "s1");
assert.strictEqual(begin.send, true);
assert.deepStrictEqual(begin.inFlight, ["s1"]);
// A second action on the same row (reschedule after
// cancel, cancel after reschedule, double cancel) is
// named busy and never sent.
let second = schedRowBeginPlan(begin.inFlight, "s1");
assert.strictEqual(second.send, false);
assert.ok(second.note.length > 0);
assert.deepStrictEqual(second.inFlight, ["s1"]);
// Other scheduled messages stay live.
let other = schedRowBeginPlan(begin.inFlight, "s2");
assert.strictEqual(other.send, true);
assert.deepStrictEqual(other.inFlight, ["s1", "s2"]);
// Settle frees only its own row.
assert.deepStrictEqual(
  schedRowSettlePlan(other.inFlight, "s1"), ["s2"]);
assert.deepStrictEqual(
  schedRowSettlePlan(other.inFlight, "s2"), ["s1"]);
// After settle the row can act again.
let again = schedRowBeginPlan(
  schedRowSettlePlan(begin.inFlight, "s1"), "s1");
assert.strictEqual(again.send, true);
// Junk ids never block and are never tracked; junk
// in-flight lists degrade to empty, never wedge a row.
for (const junk of [null, undefined, "", 7, {}]) {
  const b = schedRowBeginPlan([], junk);
  assert.strictEqual(b.send, true, String(junk));
  assert.deepStrictEqual(b.inFlight, []);
}
assert.strictEqual(
  schedRowBeginPlan("junk", "s1").send, true);
assert.deepStrictEqual(
  schedRowSettlePlan("junk", "s1"), []);
assert.deepStrictEqual(
  schedRowSettlePlan(["s1", 7, "", null], "s1"), []);
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_both_uis(self):
        for source in (JS, web_mod._CONSOLE_PAGE):
            # Both row doors (reschedule and cancel) guard
            # on begin and free the row on settle.
            self.assertGreaterEqual(
                source.count("schedRowBeginPlan("), 3)
            self.assertGreaterEqual(
                source.count("schedRowSettlePlan("), 3)


if __name__ == "__main__":
    unittest.main()
