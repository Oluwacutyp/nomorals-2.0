"""Devon web pending cancel returns the words to the composer.

Before: audit36 made Cancel queued, Dismiss undelivered and
Cancel scheduled ask first, but confirming still destroyed
the words -- "no copy is kept". A user who cancelled to edit
or re-time a message had to retype it from memory, and a
queued/undelivered note's only copy lived in this browser.
After: cancelling an own pending message puts its words back
into the message box (appended after any current draft, never
overwriting it, saved as the draft), and the confirmation
names that fate. Other-device cancels keep the old wording:
those words are not held here.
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
        block_app = _extract(JS, "pendingrestore")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "pendingrestore")
        self.assertEqual(block_app, block_con)
        cancel_app = _extract(JS, "pendingcancel")
        script = block_app + cancel_app + r"""
const assert = require("assert");
// Empty composer takes the words as-is.
assert.strictEqual(
  pendingRestoreText("", "hello there"), "hello there");
assert.strictEqual(
  pendingRestoreText("   ", "hello"), "hello");
// A current draft is never overwritten: words append after.
assert.strictEqual(
  pendingRestoreText("draft words", "queued words"),
  "draft words\n\nqueued words");
assert.strictEqual(
  pendingRestoreText("draft words\n", "queued words"),
  "draft words\n\nqueued words");
// Junk/empty words change nothing.
for (const bad of ["", "   ", null, undefined, 7, {}]) {
  assert.strictEqual(
    pendingRestoreText("keep me", bad), "keep me");
}
// Junk current draft degrades to the words alone.
assert.strictEqual(pendingRestoreText(null, "hi"), "hi");
assert.strictEqual(pendingRestoreText(7, "hi"), "hi");
// Own cancels name the restore; other-device keeps no-copy.
for (const kind of ["queued", "undelivered",
    "scheduled"]) {
  const t = pendingCancelConfirmText(kind, true);
  assert.ok(t.includes("message box"), kind + t);
  assert.ok(!t.includes("no copy is kept"), kind + t);
}
for (const kind of ["queued", "undelivered"]) {
  const t = pendingCancelConfirmText(kind, false);
  assert.ok(t.includes("no copy is kept"), kind + t);
  assert.ok(t.includes("other device"), kind + t);
}
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_restores_at_own_doors(self):
        # Vercel: queued, undelivered, scheduled restore.
        j = JS.index("function cancelQueued")
        self.assertIn("restorePendingWords(", JS[j:j + 3400])
        j = JS.index("function dismissUndelivered")
        self.assertIn("restorePendingWords(", JS[j:j + 900])
        j = JS.index('api("/console/scheduled/cancel"')
        self.assertIn("restorePendingWords(item.text)",
                      JS[j:j + 700])
        self.assertIn("function restorePendingWords", JS)
        # Console: same three doors.
        con = web_mod._CONSOLE_PAGE
        k = con.index("function cancelQueued")
        self.assertIn("restorePendingWords(", con[k:k + 2400])
        k = con.index("function dismissUndelivered")
        self.assertIn("restorePendingWords(", con[k:k + 700])
        k = con.index('call("/console/scheduled/cancel"')
        self.assertIn("restorePendingWords(item.text)",
                      con[k:k + 500])
        self.assertIn("function restorePendingWords", con)


if __name__ == "__main__":
    unittest.main()
