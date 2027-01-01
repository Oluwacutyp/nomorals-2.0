"""Devon web clear vs open remind chooser.

Before: with the remind chooser open (custom time maybe
typed), both clear confirmations said nothing about it.
Clear-everywhere then closed the chooser silently on
settle -- and while the clear was in flight the chooser
buttons stayed live, so a reminder set in that window
raced the clear: success toast, then the clear cancelled
it silently, or a confusing refusal. A chooser opened
during the flight for a newer message was also closed
unconditionally on settle. Clear-this-browser closed it
only via the rebuild toast, after confirming.

After: both confirmations name the open chooser's fate
first (closes, no reminder set, typed custom time lost);
setting a reminder while a clear-everywhere is in flight
is refused by name and not sent; the clear settle closes
only the chooser captured at confirm time, so a chooser
opened in flight survives (the rebuild refresh still
closes a pre-clear target with the discard named).
No open chooser, no extra line. Junk never names/closes.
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
        blocks = []
        for marker in ("clearconfirm", "clearflight"):
            app = _extract(JS, marker)
            con = _extract(web_mod._CONSOLE_PAGE, marker)
            self.assertEqual(app, con, marker)
            blocks.append(app)
        script = "\n".join(blocks) + r"""
const assert = require("assert");
// Open chooser, no custom time: fate named, no loss line.
var open = { open: true, custom: "" };
var t = clearEverywhereConfirmText(0, 0, 0, open);
assert.ok(t.indexOf("reminder chooser") >= 0, t);
assert.ok(t.indexOf("no reminder will be set") >= 0, t);
assert.ok(t.indexOf("custom time") < 0, t);
var l = clearLocalConfirmText(9, 0, open);
assert.ok(l.indexOf("reminder chooser") >= 0, l);
assert.ok(l.indexOf("no reminder will be set") >= 0, l);
// Typed custom time is named as lost in both confirms.
var typed = { open: true, custom: "2027-01-02T09:00" };
assert.ok(clearEverywhereConfirmText(0, 0, 0, typed)
  .indexOf("custom time") >= 0);
assert.ok(clearLocalConfirmText(9, 0, typed)
  .indexOf("custom time") >= 0);
// Closed / junk chooser state adds no line, never wedges.
for (const bad of [null, undefined, 0, "open", {},
    { open: false, custom: "2027-01-02T09:00" },
    { custom: "2027-01-02T09:00" }]) {
  assert.ok(clearEverywhereConfirmText(0, 0, 0, bad)
    .indexOf("reminder chooser") < 0, JSON.stringify(bad));
  assert.ok(clearLocalConfirmText(9, 0, bad)
    .indexOf("reminder chooser") < 0, JSON.stringify(bad));
}
// Whitespace-only custom is not a typed time.
assert.ok(clearLocalConfirmText(9, 0,
  { open: true, custom: "   " })
  .indexOf("custom time") < 0);
// Settle closes only the captured chooser.
assert.strictEqual(
  clearFlightChooserPlan("m1", "m1").closeChooser, true);
assert.strictEqual(
  clearFlightChooserPlan("m1", "m2").closeChooser, false);
assert.strictEqual(
  clearFlightChooserPlan(null, "m2").closeChooser, false);
assert.strictEqual(
  clearFlightChooserPlan("m1", null).closeChooser, false);
for (const junk of [7, {}, [], ""]) {
  assert.strictEqual(
    clearFlightChooserPlan(junk, junk).closeChooser,
    false);
}
// Remind-set during clear flight refused by name.
var busy = clearFlightRemindSetPlan(true);
assert.strictEqual(busy.send, false);
assert.ok(busy.note.indexOf("clearing") >= 0, busy.note);
assert.ok(busy.note.indexOf("not set") >= 0, busy.note);
for (const ok of [false, null, undefined, 0, "yes"]) {
  assert.strictEqual(clearFlightRemindSetPlan(ok).send,
    true);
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
            # Live chooser state reaches both confirmations.
            self.assertGreaterEqual(
                source.count("clearRemindChooserState()"), 3)
            # Remind-set checks the clear flight first.
            self.assertIn(
                "clearFlightRemindSetPlan(clearFlightInFlight)",
                source)
            # Settle closes only the captured chooser.
            self.assertIn("clearFlightChooserPlan(", source)
            self.assertIn("capturedChooserId", source)
        # Each UI reads its own custom-time input.
        self.assertIn("chat-remind-custom", JS)
        self.assertIn("remindcustom", web_mod._CONSOLE_PAGE)


if __name__ == "__main__":
    unittest.main()
