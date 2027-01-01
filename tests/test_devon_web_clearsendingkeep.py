"""Devon web clears keep a message still sending.

Before: clear-this-browser and clear-everywhere kept only
queued/undelivered entries, so a message still in flight
(sending) was dropped from the transcript and from storage
while its send closure still held it. If that send then
failed for good, the failure handler marked the detached
entry undelivered and rendered -- the user's words were
gone, with only the error note left and no Resend copy
anywhere. A reload after the clear lost it the same way:
boot recovery never saw the sending entry. After: the
shared clearlocalkeep plan also keeps sending entries
(not synced history yet), both clear-everywhere handlers
filter through the same plan instead of a looser inline
check, and both confirmations name that a still-sending
message stays until it lands or fails in view.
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
        conf_app = _extract(JS, "clearconfirm")
        conf_con = _extract(web_mod._CONSOLE_PAGE,
                            "clearconfirm")
        self.assertEqual(conf_app, conf_con)
        script = block_app + "\n" + conf_app + r"""
const assert = require("assert");
// In flight is not synced history: it stays so a later
// failure lands undelivered in view with its Resend.
assert.strictEqual(clearLocalKeep({sending: true}), true);
assert.strictEqual(clearLocalKeep(
  {sending: true, client_id: "c1"}), true);
// Queued/undelivered still stay; synced history clears.
assert.strictEqual(clearLocalKeep({queued: true}), true);
assert.strictEqual(
  clearLocalKeep({undelivered: true}), true);
assert.strictEqual(clearLocalKeep({seq: 5}), false);
assert.strictEqual(clearLocalKeep(
  {seq: 5, deleted: true}), false);
assert.strictEqual(clearLocalKeep({}), false);
// Junk never invents a keep.
for (const bad of [null, undefined, "x", 7,
    {sending: "yes"}, {sending: 1}]) {
  assert.strictEqual(clearLocalKeep(bad), false, bad);
}
// Both confirmations name the still-sending stay.
assert.ok(clearLocalConfirmText(3).includes(
  "still sending"));
assert.ok(clearEverywhereConfirmText(0, 0).includes(
  "still sending"));
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_clear_everywhere_uses_plan(self):
        # Vercel clear-everywhere filters through the plan,
        # not the looser inline undelivered/queued check
        # that dropped sending entries.
        j = JS.index('chatClearAll.addEventListener')
        seg = JS[j:j + 2000]
        # audit46: clearFlightKeepEntry is the superset
        # plan (pending stays, post-clear seq stays).
        self.assertIn("return clearFlightKeepEntry(e, chatSyncFloor);", seg)
        self.assertNotIn("return e.undelivered || e.queued;",
                         seg)
        # Console clear-everywhere: same plan.
        con = web_mod._CONSOLE_PAGE
        k = con.index('getElementById("clearall")')
        seg2 = con[k:k + 1600]
        self.assertIn("return clearFlightKeepEntry(e,syncFloor);", seg2)
        self.assertNotIn("return e.undelivered||e.queued;",
                         seg2)


if __name__ == "__main__":
    unittest.main()
