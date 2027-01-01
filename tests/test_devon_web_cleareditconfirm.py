"""Devon web clear confirm naming restored edit words.

Before: deleting one message whose edit box holds unsaved
words names their fate in the confirmation first (audit44),
but both clears -- this browser and everywhere -- said
nothing about an open unsaved edit. The entry being edited
is cleared, the box closes on the rebuild, and the words
are put back in the message box unsent; the user only
learned that from the drop toast after confirming, and
could not weigh that the edit can no longer be saved as
an edit before choosing to clear.

After: both clear confirmations count the open unsaved
edits that will not survive the clear (a box on a queued
or still-sending entry survives with its entry; an
untyped or whitespace-only box restores nothing) and name
the fate first: the words go back in the message box,
unsent, after anything already written there. No open
unsaved edit, no extra line. Junk never counts.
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
const entries = [
  { id: "m1", role: "you", seq: 3 },
  { id: "m2", role: "you", seq: 4 },
  { id: "q1", role: "you", queued: true },
  { id: "s1", role: "you", sending: true },
  { id: "u1", role: "you", undelivered: true },
  { id: "d1", role: "you", deleted: true, seq: 5 },
];
// Unsaved boxes on cleared entries count; a box on a
// queued/sending entry survives with it; undelivered and
// deleted entries drop their box on the rebuild, so
// those words restore too.
assert.strictEqual(clearUnsavedEditCount([
  { id: "m1", text: "new words", base: "old" },
  { id: "m2", text: "more", base: "old2" },
  { id: "q1", text: "queued edit", base: "q" },
  { id: "s1", text: "sending edit", base: "s" },
  { id: "u1", text: "undelivered edit", base: "u" },
  { id: "d1", text: "deleted edit", base: "d" },
], entries), 4);
// Untyped, whitespace-only and duplicate boxes restore
// nothing extra; junk never counts or wedges.
assert.strictEqual(clearUnsavedEditCount([
  { id: "m1", text: "old", base: "old" },
  { id: "m2", text: "   ", base: "old2" },
  { id: "m1", text: "dup", base: "old" },
  null, 7, { id: 9, text: "x", base: "y" },
  { id: "m2", text: 5, base: "old2" },
  { id: "m2", text: "x" },
], entries), 0);
assert.strictEqual(clearUnsavedEditCount(null, null), 0);
assert.strictEqual(clearUnsavedEditCount("x", {}), 0);
// Both confirms name the fate only when edits are open.
var t = clearEverywhereConfirmText(0, 0, 2);
assert.ok(t.indexOf("2 open unsaved edit") >= 0, t);
assert.ok(t.indexOf("cannot be saved") >= 0, t);
assert.ok(t.indexOf("message box, unsent") >= 0, t);
assert.ok(t.indexOf("already written there") >= 0, t);
var l = clearLocalConfirmText(9, 1);
assert.ok(l.indexOf("1 open unsaved edit") >= 0, l);
assert.ok(l.indexOf("message box, unsent") >= 0, l);
for (const bad of [0, null, undefined, "2", -1, NaN]) {
  assert.ok(clearEverywhereConfirmText(0, 0, bad)
    .indexOf("unsaved edit") < 0, String(bad));
  assert.ok(clearLocalConfirmText(9, bad)
    .indexOf("unsaved edit") < 0, String(bad));
}
// Fractional counts floor, never round up a promise.
assert.ok(clearLocalConfirmText(9, 1.9)
  .indexOf("1 open unsaved edit") >= 0);
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_both_uis(self):
        for source in (JS, web_mod._CONSOLE_PAGE):
            # Both clear confirms are fed the live count of
            # open unsaved edits, counted before confirming
            # so backing out changes nothing.
            self.assertTrue("clearUnsavedEditBoxes()" in source)
            self.assertTrue("clearUnsavedEditCount(" in source)
            self.assertTrue("openEditBoxes[" in source)
        # Each UI reads its own edit boxes and transcript.
        self.assertTrue(".chat-edit-box[data-edit-id]" in JS)
        self.assertTrue("chatTranscript)" in JS)
        con = web_mod._CONSOLE_PAGE
        self.assertTrue(".editbox[data-edit-id]" in con)
        # The count reaches both confirmations in both UIs.
        for source in (JS, con):
            self.assertGreaterEqual(
                source.count("clearUnsavedEditBoxes()"), 3)


if __name__ == "__main__":
    unittest.main()
