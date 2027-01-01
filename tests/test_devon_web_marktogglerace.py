"""Devon web pin/save/reaction toggle in-flight race.

Before: Pin/Save/reaction buttons stayed live while a toggle
was in flight and each click computed its want from the
stale local mark list (unchanged until the response lands),
so a double-click Pin sent pinned=true twice and ended
pinned instead of toggling back, a double-click reaction
sent the same emoji twice instead of removing it, and
pin-then-unpin style pairs let server/response order decide
the final mark. After: one toggle per mark per message in
flight; a second toggle on the same mark is named busy and
never sent, other marks and messages stay live, and settle
(success or failure) frees only its key.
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
        block_app = _extract(JS, "marktoggle")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "marktoggle")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
// Nothing in flight: the toggle may send and is marked.
let plan = markToggleBeginPlan([], "pin", "msg-1");
assert.strictEqual(plan.send, true);
assert.deepStrictEqual(plan.inFlight, ["pin:msg-1"]);
// Same mark on same message in flight: never a second
// send, refusal names the busy fate and the mark.
plan = markToggleBeginPlan(["pin:msg-1"], "pin", "msg-1");
assert.strictEqual(plan.send, false);
assert.ok(plan.note.includes("pin"), plan.note);
assert.ok(plan.note.includes("not sent"), plan.note);
assert.deepStrictEqual(plan.inFlight, ["pin:msg-1"]);
// A different mark on the same message stays live, and
// the same mark on a different message stays live.
plan = markToggleBeginPlan(["pin:msg-1"], "saved", "msg-1");
assert.strictEqual(plan.send, true);
assert.deepStrictEqual(plan.inFlight,
  ["pin:msg-1", "saved:msg-1"]);
plan = markToggleBeginPlan(["pin:msg-1"], "pin", "msg-2");
assert.strictEqual(plan.send, true);
plan = markToggleBeginPlan(["pin:msg-1"], "react", "msg-1");
assert.strictEqual(plan.send, true);
// Junk in-flight state never blocks a real toggle.
for (const junk of [null, undefined, 0, "", {}]) {
  const p = markToggleBeginPlan(junk, "pin", "msg-1");
  assert.strictEqual(p.send, true);
  assert.deepStrictEqual(p.inFlight, ["pin:msg-1"]);
}
// Junk kinds/ids are not tracked (server refuses in words).
for (const [kind, id] of [[null, "msg-1"], ["bogus", "msg-1"],
    ["pin", null], ["pin", ""], ["pin", 42]]) {
  const p = markToggleBeginPlan([], kind, id);
  assert.strictEqual(p.send, true);
  assert.deepStrictEqual(p.inFlight, []);
}
// Settle frees only that mark's key.
assert.deepStrictEqual(
  markToggleSettlePlan(["pin:msg-1", "saved:msg-1"],
    "pin", "msg-1"),
  ["saved:msg-1"]);
assert.deepStrictEqual(
  markToggleSettlePlan(["pin:msg-1"], "pin", "msg-9"),
  ["pin:msg-1"]);
assert.deepStrictEqual(
  markToggleSettlePlan(null, "pin", "msg-1"), []);
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_both_uis(self):
        for source in (JS, web_mod._CONSOLE_PAGE):
            # All three doors guard, not just one.
            self.assertGreaterEqual(
                source.count("markToggleBeginPlan("), 4)
            # Settle on success and failure per door.
            self.assertGreaterEqual(
                source.count("markToggleSettlePlan("), 7)
            for kind in ('"pin"', '"saved"', '"react"'):
                self.assertIn(
                    "markToggleBeginPlan(markToggleInFlight",
                    source)
                self.assertIn(kind, source)


if __name__ == "__main__":
    unittest.main()
