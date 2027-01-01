"""Devon web reminder-row snooze/cancel race.

Before: reminder rows stayed live while a snooze or cancel
was in flight. Snooze then Cancel (or Cancel then Snooze)
sent both, so whichever the server processed last won --
a cancelled reminder could resurrect, or a snoozed one
vanish -- and a double-click Cancel error-toasted after
success. After: one action per reminder in flight; a
second action on the same reminder is named busy and
never sent, other reminders stay live, and settle (success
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
        block_app = _extract(JS, "remindrow")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "remindrow")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
// Nothing in flight: the action may send and is marked.
let plan = remindRowBeginPlan([], "rem-1");
assert.strictEqual(plan.send, true);
assert.deepStrictEqual(plan.inFlight, ["rem-1"]);
// Same reminder already in flight: never a second send,
// refusal names the busy fate.
plan = remindRowBeginPlan(["rem-1"], "rem-1");
assert.strictEqual(plan.send, false);
assert.ok(plan.note.includes("Already"), plan.note);
assert.ok(plan.note.includes("not sent"), plan.note);
assert.deepStrictEqual(plan.inFlight, ["rem-1"]);
// A different reminder stays live.
plan = remindRowBeginPlan(["rem-1"], "rem-2");
assert.strictEqual(plan.send, true);
assert.deepStrictEqual(plan.inFlight, ["rem-1", "rem-2"]);
// Junk in-flight state never blocks a real action.
for (const junk of [null, undefined, 0, "", {}]) {
  const p = remindRowBeginPlan(junk, "rem-1");
  assert.strictEqual(p.send, true);
  assert.deepStrictEqual(p.inFlight, ["rem-1"]);
}
// Junk ids are not tracked (server refuses in words).
for (const junk of [null, undefined, 42, "", {}]) {
  const p = remindRowBeginPlan([], junk);
  assert.strictEqual(p.send, true);
  assert.deepStrictEqual(p.inFlight, []);
}
// Settle frees only that reminder.
assert.deepStrictEqual(
  remindRowSettlePlan(["rem-1", "rem-2"], "rem-1"),
  ["rem-2"]);
assert.deepStrictEqual(
  remindRowSettlePlan(["rem-1"], "rem-9"), ["rem-1"]);
assert.deepStrictEqual(remindRowSettlePlan(null, "rem-1"),
  []);
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_both_uis(self):
        for source in (JS, web_mod._CONSOLE_PAGE):
            self.assertIn("remindRowBeginPlan(", source)
            self.assertIn("remindRowSettlePlan(", source)
            # Both doors guard, not just one.
            self.assertGreaterEqual(
                source.count("remindRowBeginPlan("), 3)
            self.assertGreaterEqual(
                source.count("remindRowSettlePlan("), 5)


if __name__ == "__main__":
    unittest.main()
