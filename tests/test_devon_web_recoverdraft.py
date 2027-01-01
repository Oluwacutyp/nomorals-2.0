"""Devon web boot-recovery draft fate.

Before: recoverSending cleared the composer and deleted the
whole draft (syncing the deletion to other devices) whenever
the restored draft text happened to equal a recovered
interrupted send's text. But send capture already emptied
the composer and cleared the draft, so any draft present at
boot is newer work typed after that send started — possibly
with a reply quote (whose bar was left orphaned) and an
attachment count. Text equality cannot prove it is the
recovered message.
After: recovery never clears the composer/draft; a same-text
draft is kept whole and the recovery note says so.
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
        block_app = _extract(JS, "recoverdraft")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "recoverdraft")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
// Same text as the recovered send: newer draft, kept whole.
let plan = recoverDraftPlan("hello", "hello", true, 2);
assert.strictEqual(plan.keepDraft, true);
assert.strictEqual(plan.clearComposer, false);
let note = recoverDraftKeptNote(plan);
assert.ok(note.includes("kept"), note);
assert.ok(note.includes("quote"), note);
// Same text, no quote/attachments: still kept, plain note.
plan = recoverDraftPlan("hello", "hello", false, 0);
assert.strictEqual(plan.keepDraft, true);
assert.ok(recoverDraftKeptNote(plan).includes("kept"));
// Different or empty composer: nothing to name, never clear.
for (const text of ["other", ""]) {
  plan = recoverDraftPlan("hello", text, true, 1);
  assert.strictEqual(plan.clearComposer, false);
  assert.strictEqual(recoverDraftKeptNote(plan), "");
}
// Junk never clears, never crashes, never invents a note.
for (const junk of [null, undefined, 42, {}]) {
  plan = recoverDraftPlan(junk, "hello", true, 1);
  assert.strictEqual(plan.clearComposer, false);
  assert.strictEqual(recoverDraftKeptNote(plan), "");
  plan = recoverDraftPlan("hello", junk, true, 1);
  assert.strictEqual(plan.clearComposer, false);
  assert.strictEqual(recoverDraftKeptNote(plan), "");
}
assert.strictEqual(recoverDraftKeptNote(null), "");
assert.strictEqual(recoverDraftKeptNote({}), "");
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_both_uis(self):
        # Vercel: recovery consults the plan, never clears
        # composer/draft, note joins the recovery message.
        j = JS.index("function recoverSending()")
        seg = JS[j:j + 2600]
        self.assertIn("recoverDraftPlan(entry.text", seg)
        self.assertIn("recoverDraftKeptNote(", seg)
        self.assertNotIn('input.value = ""', seg)
        self.assertNotIn("clearDraft()", seg)
        # Console: same shape, compact style.
        con = web_mod._CONSOLE_PAGE
        k = con.index("function recoverSending()")
        seg = con[k:k + 1800]
        self.assertIn("recoverDraftPlan(entry.text", seg)
        self.assertIn("recoverDraftKeptNote(", seg)
        self.assertNotIn('box.value=""', seg)
        self.assertNotIn("clearDraft()", seg)


if __name__ == "__main__":
    unittest.main()
