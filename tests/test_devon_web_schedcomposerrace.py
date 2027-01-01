"""Devon web scheduled composer race.

Before: Schedule captured the composer words and disabled only
the Schedule button. The box stayed editable while the request
was in flight, but success unconditionally emptied it, cleared
the reply quote and deleted the draft -- so words typed (or a
quote picked) while scheduling were silently destroyed, even
though they were never part of the scheduled message.
After: success clears the composer only when text and reply
quote are exactly what was scheduled; anything changed in
flight stays in the box and is saved as the draft.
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
        block_app = _extract(JS, "schedcomposer")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "schedcomposer")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
// Untouched composer: clear exactly what was scheduled.
assert.deepStrictEqual(
  scheduledComposerPlan("later words", "later words", "m1", "m1"),
  { clearText: true, clearReply: true, saveDraft: false });
assert.deepStrictEqual(
  scheduledComposerPlan("later words", "later words", "", ""),
  { clearText: true, clearReply: true, saveDraft: false });
// Words typed/edited while scheduling survive.
for (const cur of ["later words\nand more", "edited",
                   "", "later words "]) {
  assert.deepStrictEqual(
    scheduledComposerPlan(cur, "later words", "m1", "m1"),
    { clearText: false, clearReply: false, saveDraft: true },
    JSON.stringify(cur));
}
// A quote picked/changed in flight survives too.
assert.deepStrictEqual(
  scheduledComposerPlan("later words", "later words", "m2", "m1"),
  { clearText: false, clearReply: false, saveDraft: true });
assert.deepStrictEqual(
  scheduledComposerPlan("later words", "later words", "m2", ""),
  { clearText: false, clearReply: false, saveDraft: true });
// Junk never clears.
for (const args of [[null, "x", "", ""], ["x", null, "", ""],
                    [42, 42, "", ""], ["x", "x", {}, {}]]) {
  const plan = scheduledComposerPlan(...args);
  if (args[0] === "x" && args[1] === "x") {
    assert.strictEqual(plan.clearText, true);
  } else {
    assert.strictEqual(plan.clearText, false, JSON.stringify(args));
  }
}
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_success_uses_plan_both_uis(self):
        # Vercel handler captures the reply id, plans on
        # success, and never clears unconditionally.
        j = JS.index('var schedBtn = $("chat-sched-btn")')
        seg = JS[j:j + 2600]
        self.assertIn("scheduledReplyId", seg)
        self.assertIn("scheduledComposerPlan(", seg)
        self.assertIn("plan.clearText", seg)
        self.assertIn("plan.clearReply", seg)
        self.assertIn("plan.saveDraft", seg)
        self.assertNotIn('if (box) box.value = "";', seg)
        # Console handler, same shape.
        con = web_mod._CONSOLE_PAGE
        k = con.index('var schedBtn=document.getElementById("schedbtn")')
        seg = con[k:k + 1800]
        self.assertIn("scheduledReplyId", seg)
        self.assertIn("scheduledComposerPlan(", seg)
        self.assertIn("plan.clearText", seg)
        self.assertIn("plan.clearReply", seg)
        self.assertIn("plan.saveDraft", seg)
        self.assertNotIn('if(box)box.value="";clearReply();clearDraft();',
                         seg)


if __name__ == "__main__":
    unittest.main()
