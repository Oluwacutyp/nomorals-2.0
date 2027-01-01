"""Devon web clear-everywhere confirmation.

Before: deleting one message asked for confirmation, but
"Clear everywhere" -- which wipes the synced transcript
on every device, removes pins/saved/reactions and cancels
reminders, irreversibly -- fired on a single click with no
confirmation at all. It also never named the trap the
audit27/28/29 successor notes flagged: scheduled
messages are NOT cancelled by the clear (the server only
rebuilds their quotes), so they still send into the
cleared chat afterwards, unnamed before or after.

After: a pure identical clearconfirm block builds the
confirmation words in both UIs -- cannot be undone, what
is removed, reminders cancelled with their count, and
scheduled messages explicitly not cancelled with their
count (cancel them in Scheduled first) -- and the
post-clear note repeats the scheduled count still to
send. No behaviour change beyond asking first and
naming it: the clear itself is untouched.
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
        block_app = _extract(JS, "clearconfirm")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "clearconfirm")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
// With scheduled + reminders pending, both are named
// with counts and opposite fates.
var t = clearEverywhereConfirmText(2, 3);
assert.ok(t.indexOf("every device") >= 0, t);
assert.ok(t.indexOf("cannot be undone") >= 0, t);
assert.ok(t.indexOf("3 reminder") >= 0, t);
assert.ok(t.indexOf("cancelled") >= 0, t);
assert.ok(t.indexOf("2 scheduled") >= 0, t);
assert.ok(t.indexOf("NOT be cancelled") >= 0, t);
assert.ok(t.indexOf("still send") >= 0, t);
assert.ok(t.indexOf("Scheduled first") >= 0, t);
assert.ok(t.indexOf("memory and session") >= 0, t);
// None known: still warns scheduled are not cancelled
// (the local list can be stale), invents no count.
var t0 = clearEverywhereConfirmText(0, 0);
assert.ok(t0.indexOf("not cancelled") >= 0, t0);
assert.ok(t0.indexOf("0 scheduled") < 0, t0);
assert.ok(t0.indexOf("0 reminder") < 0, t0);
// Junk counts degrade to the generic warning, never
// NaN/negative words in the dialog.
[null, undefined, "2", -1, NaN, {}].forEach(function (j) {
  var tj = clearEverywhereConfirmText(j, j);
  assert.ok(tj.indexOf("NaN") < 0, tj);
  assert.ok(tj.indexOf("-1") < 0, tj);
  assert.ok(tj.indexOf("cannot be undone") >= 0, tj);
});
// Fractional counts floor, never round up a promise.
assert.ok(clearEverywhereConfirmText(1.9, 0)
  .indexOf("1 scheduled") >= 0);
// Post-clear note names what will still send, or
// stays silent when nothing is scheduled.
assert.ok(clearEverywhereDoneText(2)
  .indexOf("2 scheduled") >= 0);
assert.ok(clearEverywhereDoneText(2)
  .indexOf("still send") >= 0);
assert.strictEqual(clearEverywhereDoneText(0), "");
assert.strictEqual(clearEverywhereDoneText(null), "");
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_both_uis(self):
        for source in (JS, web_mod._CONSOLE_PAGE):
            # The clear asks first, with the pure words,
            # fed by the live scheduled/reminder lists.
            self.assertTrue(
                "confirm(clearEverywhereConfirmText("
                in source)
            self.assertTrue("schedItems.length" in source)
            # Post-clear note repeats the scheduled fate.
            self.assertTrue(
                "clearEverywhereDoneText(schedItems.length)"
                in source)
        # Reminder count comes from each UI's own list.
        self.assertTrue(
            "chatReminders.length" in JS)
        self.assertTrue(
            "reminderList.length" in web_mod._CONSOLE_PAGE)


if __name__ == "__main__":
    unittest.main()
