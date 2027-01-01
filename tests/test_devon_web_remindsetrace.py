"""Devon web reminder-set chooser race.

Before: the remind chooser stayed live while a set was in
flight. A double-click on "In 1 hour" set two reminders
(the preset times differ by milliseconds, so the server's
exact-time dedupe misses), clicking 1h then Tomorrow set
both, and a success landing after the user cancelled and
reopened the chooser for another message closed that new
chooser and dropped its target.
After: one set in flight at a time (a second pick is named
busy, never silently sent), chooser buttons disable while
setting, and a settle only closes the chooser when it still
targets the message that was sent.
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
        block_app = _extract(JS, "remindset")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "remindset")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
// Nothing in flight: the pick may send.
let plan = remindSetBeginPlan(false);
assert.strictEqual(plan.send, true);
// A set already in flight: never a second send, and the
// refusal names the busy fate instead of silence.
plan = remindSetBeginPlan(true);
assert.strictEqual(plan.send, false);
assert.ok(plan.note.includes("setting the previous"), plan.note);
assert.ok(plan.note.includes("not sent"), plan.note);
// Junk in-flight values never block a real pick.
for (const junk of [null, undefined, 0, "", {}]) {
  assert.strictEqual(remindSetBeginPlan(junk).send, true);
}
// Settle closes the chooser only when it still targets
// the message that was sent.
assert.strictEqual(
  remindSetDonePlan("msg-1", "msg-1").closeChooser, true);
// Cancelled and reopened for another message: the new
// chooser and its target survive the old settle.
assert.strictEqual(
  remindSetDonePlan("msg-1", "msg-2").closeChooser, false);
// Chooser already closed: nothing to close.
assert.strictEqual(
  remindSetDonePlan("msg-1", null).closeChooser, false);
// Junk sent ids never close anything.
for (const junk of [null, undefined, 42, "", {}]) {
  assert.strictEqual(
    remindSetDonePlan(junk, junk).closeChooser, false);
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
            # The in-flight guard gates every set.
            self.assertIn("remindSetBeginPlan(", source)
            self.assertIn("remindSetInFlight", source)
            # A settle consults the done plan before
            # closing the chooser.
            self.assertIn("remindSetDonePlan(", source)
            # Chooser controls disable while setting.
            self.assertIn("setRemindChooserBusy(", source)


if __name__ == "__main__":
    unittest.main()
