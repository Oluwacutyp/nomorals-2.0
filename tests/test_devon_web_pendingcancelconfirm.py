"""Devon web pending cancels ask before destroying words.

Before: deleting one synced message and both clears ask
first, but Cancel queued, Dismiss undelivered and Cancel
scheduled fired on a single click. None had reached Devon
(or, for scheduled, will now never reach Devon), there is
no undo and no copy is kept -- a queued/undelivered note's
only resendable copy lives in this browser, and Dismiss
sits beside Resend. One misclick destroyed the words.
After: a shared pure pendingcancel block builds the
confirmation naming that fate, and every handler confirms
before touching outbox/transcript/sync/server state, so
cancelling the dialog leaves everything untouched.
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
        block_app = _extract(JS, "pendingcancel")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "pendingcancel")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
for (const kind of ["queued", "undelivered",
    "scheduled"]) {
  const t = pendingCancelConfirmText(kind, true);
  // Audit37: own words return to the message box.
  assert.ok(t.includes("message box"), kind);
  assert.ok(!t.includes("no copy is kept"), kind);
}
for (const kind of ["queued", "undelivered"]) {
  const t = pendingCancelConfirmText(kind, false);
  assert.ok(t.includes("cannot be undone"), kind);
  assert.ok(t.includes("no copy is kept"), kind);
}
assert.ok(pendingCancelConfirmText("queued", true)
  .includes("not been sent"));
assert.ok(pendingCancelConfirmText("undelivered", true)
  .includes("never reached Devon"));
assert.ok(pendingCancelConfirmText("scheduled", true)
  .includes("will not be sent"));
// Other-device rows name whose copy dies.
assert.ok(pendingCancelConfirmText("queued", false)
  .includes("other device"));
assert.ok(pendingCancelConfirmText("undelivered", false)
  .includes("other device"));
// Junk kind still asks, generically, never silently.
for (const bad of [null, undefined, "x", 7, {}]) {
  const t = pendingCancelConfirmText(bad, true);
  assert.ok(t.includes("cannot be undone"), bad);
}
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_handlers_confirm_first(self):
        # Vercel: queued, undelivered (own + other device),
        # scheduled.
        j = JS.index("function cancelQueued")
        self.assertIn(
            'confirm(pendingCancelConfirmText("queued", mine))',
            JS[j:j + 2600])
        j = JS.index("function dismissUndelivered")
        self.assertIn(
            'confirm(pendingCancelConfirmText(\n'
            '        "undelivered", true))', JS[j:j + 700])
        self.assertIn(
            'pendingCancelConfirmText(\n'
            '                "undelivered", false)', JS)
        j = JS.index('api("/console/scheduled/cancel"')
        self.assertIn(
            'confirm(pendingCancelConfirmText(\n'
            '            "scheduled", true))', JS[j - 700:j])
        # Console: same four doors.
        con = web_mod._CONSOLE_PAGE
        k = con.index("function cancelQueued")
        self.assertIn(
            'confirm(pendingCancelConfirmText("queued",mine))',
            con[k:k + 2000])
        k = con.index("function dismissUndelivered")
        self.assertIn(
            'confirm(pendingCancelConfirmText('
            '"undelivered",true))', con[k:k + 500])
        self.assertIn(
            'pendingCancelConfirmText("undelivered",false)',
            con)
        k = con.index('call("/console/scheduled/cancel"')
        self.assertIn(
            'confirm(pendingCancelConfirmText('
            '"scheduled",true))', con[k - 500:k])


if __name__ == "__main__":
    unittest.main()
