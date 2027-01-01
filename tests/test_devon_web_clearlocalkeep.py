"""Devon web clear-this-browser keeps undelivered notes.

Before: the clear-local confirmation promised "Queued and
undelivered messages stay", but both handlers kept only
queued entries. An undelivered note never reached Devon and
its attachment bytes never sync, so this browser holds the
only resendable copy -- clearing locally silently destroyed
it while claiming it stayed. The confirm count also counted
undelivered notes as cleared. After: both UIs share a pure
clearlocalkeep plan (queued or undelivered entries stay,
everything else clears), both handlers filter and count
through it, matching clear-everywhere's keep rule.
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
        block_app = _extract(JS, "clearlocalkeep")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "clearlocalkeep")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
// Queued and undelivered stay: neither has reached Devon
// as a synced entry, and undelivered bytes never sync.
assert.strictEqual(clearLocalKeep({queued: true}), true);
assert.strictEqual(
  clearLocalKeep({undelivered: true}), true);
assert.strictEqual(clearLocalKeep(
  {queued: true, undelivered: true}), true);
// Synced history clears, including deleted/edited rows.
assert.strictEqual(clearLocalKeep({seq: 5}), false);
assert.strictEqual(clearLocalKeep(
  {seq: 5, deleted: true}), false);
assert.strictEqual(clearLocalKeep({}), false);
// Junk never invents a keep.
for (const bad of [null, undefined, "x", 7,
    {queued: "yes"}, {undelivered: 1}]) {
  assert.strictEqual(clearLocalKeep(bad), false, bad);
}
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_both_handlers_keep_and_count(self):
        # Vercel: confirm count excludes kept entries and
        # the filter keeps through the shared plan.
        j = JS.index('$("chat-clear").addEventListener')
        seg = JS[j:j + 1400]
        self.assertIn("!clearLocalKeep(e)", seg)
        self.assertIn("return clearLocalKeep(e);", seg)
        self.assertNotIn("return e.queued;", seg)
        # Console: same keep/count through the plan.
        con = web_mod._CONSOLE_PAGE
        k = con.index('document.getElementById("clear")')
        seg2 = con[k:k + 900]
        self.assertIn("!clearLocalKeep(e)", seg2)
        self.assertIn("return clearLocalKeep(e);", seg2)
        self.assertNotIn("return e.queued;", seg2)


if __name__ == "__main__":
    unittest.main()
