"""Devon web remind-chooser refresh in both UIs.

Before: the remind chooser was a frozen snapshot with a
generic label. Deleting its message (here or on another
device), clearing this browser, or clearing everywhere on
another device (epoch bump) left the chooser open targeting
a dead entry; picking a time then hit the server refusal
and the chooser stayed open for retries against nothing.
After: a pure identical remindchooser plan refreshes the
open chooser on every rebuild -- edited words follow in a
label that names the message, a deleted or clear-floor
target closes it with the discard named, absence alone
changes nothing, and an epoch bump closes it outright.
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
        block_app = _extract(JS, "remindchooser")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "remindchooser")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
const E = (id, seq, text, extra) => Object.assign(
  {id: id, seq: seq, role: "user", text: text},
  extra || {});
const target = remindChooserTarget(E("e1", 5, "call mum"));
assert.deepStrictEqual(target,
  {id: "e1", role: "user", text: "call mum", seq: 5});
assert.strictEqual(
  remindChooserTarget(E("e1", 5, "x", {deleted: true})),
  null);
assert.strictEqual(
  remindChooserTarget(E("e1", 5, "x", {queued: true})),
  null);
assert.strictEqual(remindChooserTarget(null), null);
assert.strictEqual(remindChooserTarget({id: "a b"}), null);
// Unchanged target keeps, label names the message.
let plan = remindChooserPlan(target, [E("e1", 5, "call mum")], 0);
assert.strictEqual(plan.action, "keep");
assert.strictEqual(plan.changed, false);
assert.strictEqual(remindChooserLabel(target),
  "Remind me about this message: you: call mum");
// Edited on another device: words follow, marked edited.
plan = remindChooserPlan(target,
  [E("e1", 5, "call dad", {edited: true})], 0);
assert.strictEqual(plan.action, "keep");
assert.strictEqual(plan.changed, true);
assert.strictEqual(remindChooserLabel(plan.target),
  "Remind me about this message: you: call dad (edited)");
// Deleted (here or synced in): close, reason named.
assert.deepStrictEqual(
  remindChooserPlan(target,
    [E("e1", 5, "", {deleted: true})], 0),
  {action: "close", reason: "deleted"});
// This-browser clear floor at/above the target closes it,
// whether the entry row is still present or already gone.
assert.deepStrictEqual(
  remindChooserPlan(target, [E("e1", 5, "call mum")], 5),
  {action: "close", reason: "cleared"});
assert.deepStrictEqual(
  remindChooserPlan(target, [], 9),
  {action: "close", reason: "cleared"});
// Absence alone (aged out of the retained window) keeps:
// the server may still resolve it, absence never lies.
plan = remindChooserPlan(target, [E("e2", 6, "newer")], 0);
assert.strictEqual(plan.action, "keep");
assert.strictEqual(plan.changed, false);
// No chooser open / junk target.
assert.deepStrictEqual(remindChooserPlan(null, [], 0),
  {action: "none"});
assert.deepStrictEqual(
  remindChooserPlan({id: "a b"}, [], 0),
  {action: "close", reason: "gone"});
// Devon target, long words truncated in the label only.
const devon = remindChooserTarget(
  {id: "e9", seq: 7, role: "devon",
   text: "x".repeat(200)});
assert.strictEqual(remindChooserLabel(devon),
  "Remind me about this message: Devon: " +
  "x".repeat(120) + "…");
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_both_uis(self):
        for source in (JS, web_mod._CONSOLE_PAGE):
            # Open builds the cleaned target + naming label.
            self.assertTrue("remindChooserTarget(entry)" in source)
            self.assertTrue("remindChooserLabel(" in source)
            # Refresh runs on every transcript rebuild.
            self.assertTrue("refreshRemindChooser();" in source)
            self.assertTrue(
                "remindChooserPlan(remindTarget," in source)
            # A server refusal naming a dead target closes
            # the chooser instead of leaving it retryable.
            self.assertTrue("entry_deleted" in source)
            self.assertTrue("entry_unknown" in source)


if __name__ == "__main__":
    unittest.main()
