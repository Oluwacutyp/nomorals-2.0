"""Devon web delete-with-open-edit fate.

Before: deleting a message (own Delete click, another
device, or a clear) while its edit box held unsaved words
discarded those words; the only notice was a toast after
they were already gone, and the delete confirmation never
mentioned the open edit. A second Delete click in flight
could also error-toast after success.
After: unsaved edit words are put back in the message box
(appended after any draft, saved as draft), the delete
confirmation names that fate, and Delete disables in
flight. An untyped box restores nothing -- those words are
the message being deleted.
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
        block_app = _extract(JS, "deleteedit")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "deleteedit")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
// Unsaved words differing from base: restore them.
let plan = deleteEditPlan("newer words", "old words");
assert.strictEqual(plan.restore, true);
assert.strictEqual(plan.words, "newer words");
assert.ok(deleteMessageConfirmText(plan)
  .includes("unsaved edit"));
assert.ok(deleteMessageConfirmText(plan)
  .includes("message box"));
// Untyped box: words are the deleted message itself.
plan = deleteEditPlan("old words", "old words");
assert.strictEqual(plan.restore, false);
assert.strictEqual(plan.words, "");
assert.ok(!deleteMessageConfirmText(plan)
  .includes("unsaved edit"));
// Emptied box: nothing to restore.
for (const text of ["", "   "]) {
  plan = deleteEditPlan(text, "old words");
  assert.strictEqual(plan.restore, false);
}
// Junk never restores, never crashes.
for (const junk of [null, undefined, 42, {}]) {
  assert.strictEqual(
    deleteEditPlan(junk, "old").restore, false);
  assert.strictEqual(
    deleteEditPlan("new", junk).restore, false);
}
assert.ok(deleteMessageConfirmText(null)
  .includes("Delete this message"));
// Drop notes name the restored fate, not a discard.
let note = editDropNote("deleted", true);
assert.ok(note.includes("deleted"), note);
assert.ok(note.includes("message box"), note);
assert.ok(!note.includes("discarded"), note);
note = editDropNote("gone", true);
assert.ok(note.includes("message box"), note);
note = editDropNote("deleted", false);
assert.ok(note.includes("could not be kept"), note);
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_both_uis(self):
        for source in (JS, web_mod._CONSOLE_PAGE):
            # Delete confirmation consults the open edit box.
            self.assertIn("deleteMessageConfirmText(", source)
            self.assertIn("deleteEditPlan(", source)
            # Dropped unsaved edits restore, not discard.
            self.assertIn("editDropNote(", source)
            self.assertIn("restorePendingWords(d.text)",
                          source)
            # The old silent-discard wording is gone from
            # the drop path (pure block owns the note).
            self.assertNotIn(
                "your unsaved edit was discarded", source)


if __name__ == "__main__":
    unittest.main()
