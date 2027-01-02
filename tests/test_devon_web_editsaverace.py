"""Devon web edit-save race.

Before: Save edit captured the box text but left the box
editable (and Save/Cancel live) while the request was in
flight, yet success unconditionally removed the box. Words
typed while saving — never part of the saved edit — were
silently destroyed, a second Save click sent twice, and
Cancel during flight still let the edit land.
After: Save/Cancel disable in flight; success closes the
box only when it still holds exactly the saved words, and
newer words stay open unsaved with the base moved to the
saved text, named in the success note.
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
        block_app = _extract(JS, "editsave")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "editsave")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
// Untouched box: close it, no kept-words note.
let plan = editSavePlan("hello", "hello");
assert.strictEqual(plan.keepBox, false);
assert.strictEqual(editSaveKeptNote(plan), "");
// Words typed in flight: box stays, note names the fate.
plan = editSavePlan("hello", "hello again");
assert.strictEqual(plan.keepBox, true);
let note = editSaveKeptNote(plan);
assert.ok(note.includes("newer words"), note);
assert.ok(note.includes("unsaved"), note);
// Even clearing the box in flight is a newer state.
plan = editSavePlan("hello", "");
assert.strictEqual(plan.keepBox, true);
// Junk never closes a box it cannot read, never crashes.
for (const junk of [null, undefined, 42, {}]) {
  assert.strictEqual(editSavePlan("hello", junk).keepBox,
                     true);
  assert.strictEqual(editSavePlan(junk, "hello").keepBox,
                     true);
}
assert.strictEqual(editSaveKeptNote(null), "");
assert.strictEqual(editSaveKeptNote({}), "");
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_both_uis(self):
        # Vercel: buttons disable in flight, success consults
        # the plan before done(), base moves to saved text.
        j = JS.index("function startEdit(entry, bubble")
        seg = JS[j:j + 4600]  # audit76/79/84 handlers
        self.assertIn("save.disabled = true", seg)
        self.assertIn("cancel.disabled = true", seg)
        self.assertIn("editSavePlan(sentText, box.value)",
                      seg)
        self.assertIn("openEditBoxes[entry.id].base = "
                      "sentText", seg)
        # audit76: cancel handler also calls done();
        # anchor on the save-settle done() specifically
        self.assertLess(seg.index("editSavePlan("),
                        seg.index("} else {\n          done(\"save\");"))
        self.assertIn("editSaveKeptNote(plan)", seg)
        # Console: same shape, compact style.
        con = web_mod._CONSOLE_PAGE
        k = con.index("function startEdit(e,row,restored)")
        seg = con[k:k + 3200]  # audit76/79/84 handlers
        self.assertIn("save.disabled=true", seg)
        self.assertIn("cancel.disabled=true", seg)
        self.assertIn("editSavePlan(text,box.value)", seg)
        self.assertIn("openEditBoxes[e.id].base=text", seg)
        self.assertLess(seg.index("editSavePlan("),
                        seg.index('else done("save");'))
        self.assertIn("editSaveKeptNote(plan)", seg)


if __name__ == "__main__":
    unittest.main()
