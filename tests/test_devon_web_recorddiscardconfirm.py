"""Devon web voice recording discard asks first.

Before: a finished voice note (up to 5:00, held only in this
browser until Send) was destroyed on a single click at three
doors -- Discard and Re-record beside the preview, and Record
voice again, whose startRecording cleared it before even
asking for the microphone, so a denied permission also lost
it. Deleting one synced message and cancelling a pending
message ask first; the only copy of a recording did not.
After: every door that would destroy a finished recording
confirms first, naming its length and that no copy is kept,
and a new recording only replaces the old one once the
microphone is actually granted.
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
        block_app = _extract(JS, "recorddiscard")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "recorddiscard")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
// Each door names its own fate.
for (const action of ["discard", "rerecord", "record"]) {
  const t = recordDiscardConfirmText(action, 125000, 204800);
  assert.ok(t.includes("2:05"), action + t);
  assert.ok(t.includes("200 KB"), action + t);
  assert.ok(t.includes("only copy"), action + t);
  assert.ok(t.includes("cannot be undone"), action + t);
}
assert.ok(recordDiscardConfirmText("discard", 5000, 1024)
  .includes("Discard"));
assert.ok(recordDiscardConfirmText("rerecord", 5000, 1024)
  .includes("Re-record"));
assert.ok(recordDiscardConfirmText("record", 5000, 1024)
  .includes("Record a new"));
// Junk action still asks; junk numbers degrade safely.
const junk = recordDiscardConfirmText("bogus", "x", null);
assert.ok(junk.includes("only copy"), junk);
assert.ok(!junk.includes("NaN"), junk);
assert.ok(!junk.includes("undefined"), junk);
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_all_doors_confirm_and_mic_first(self):
        # Vercel: Discard confirms; Re-record defers to the
        # guarded start; start confirms before destroying and
        # clears only after the microphone is granted.
        j = JS.index('chatRecordDiscard.addEventListener')
        self.assertIn('confirmRecordDiscard("discard")',
                      JS[j:j + 500])
        j = JS.index('chatRecordAgain.addEventListener')
        seg = JS[j:j + 400]
        self.assertIn('startRecording("rerecord")', seg)
        self.assertNotIn("clearRecording()", seg)
        j = JS.index("function startRecording(action)")
        seg = JS[j:j + 1400]
        self.assertIn('confirmRecordDiscard(action', seg)
        self.assertLess(seg.index("getUserMedia"),
                        seg.index("clearRecording()"))
        # Console: same three doors.
        con = web_mod._CONSOLE_PAGE
        k = con.index("recDiscardBtn.onclick")
        self.assertIn('confirmRecordDiscard("discard")',
                      con[k:k + 400])
        k = con.index("recAgainBtn.onclick")
        seg = con[k:k + 300]
        self.assertIn('startRecording("rerecord")', seg)
        self.assertNotIn("clearRecording()", seg)
        k = con.index("function startRecording(action)")
        seg = con[k:k + 900]
        self.assertIn('confirmRecordDiscard(action', seg)
        self.assertLess(seg.index("getUserMedia"),
                        seg.index("clearRecording()"))


if __name__ == "__main__":
    unittest.main()
