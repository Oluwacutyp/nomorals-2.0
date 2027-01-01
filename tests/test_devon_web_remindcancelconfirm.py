"""Devon web reminder cancel asks first and offers undo.

Before: Cancel reminder fired on one click with no
confirmation and no undo, sitting beside the Snooze
buttons. Every sibling destructive door asks first
(delete, both clears, cancel queued/undelivered/
scheduled) and pending cancels restore their words.
A stray click lost the exact due time; for a deleted
or aged-out message the reminder cannot be set again
at all (the server refuses entry_deleted /
entry_unknown), and even for a retained message the
custom time was gone.
After: a shared pure remindcancel block builds the
confirmation naming that fate, both handlers confirm
before touching row/server state (busy checked first,
committed only after confirmation), and a restorable
cancel leaves an Undo door in the panel that re-sets
the same entry for exactly the same time.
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
        block_app = _extract(JS, "remindcancel")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "remindcancel")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
const now = 1800000000000;
const live = { reminder_id: "remind-1", id: "e1",
  remind_at: now / 1000 + 3600 };
// Restorable: undo carries exact entry + time.
const plan = remindCancelUndoPlan(live, now);
assert.deepStrictEqual(plan.undo,
  { reminder_id: "remind-1", id: "e1",
    remind_at: now / 1000 + 3600 });
const t = remindCancelConfirmText(live, now);
assert.ok(t.includes("Cancel this reminder?"), t);
assert.ok(t.includes("Undo"), t);
assert.ok(t.includes("exactly the same time"), t);
// Deleted / aged-out targets can never be re-set.
for (const dead of [
    { reminder_id: "r2", id: "e2",
      remind_at: now / 1000 + 3600, deleted: true },
    { reminder_id: "r3", id: "e3",
      remind_at: now / 1000 + 3600,
      unavailable: true }]) {
  assert.strictEqual(
    remindCancelUndoPlan(dead, now).undo, null);
  const d = remindCancelConfirmText(dead, now);
  assert.ok(d.includes("cannot be set again"), d);
  assert.ok(d.includes("cannot be undone"), d);
  assert.ok(!d.includes("Undo in this panel"), d);
}
// Past / too-close / too-far times are not restorable.
for (const at of [now / 1000 - 60, now / 1000 + 2,
    now / 1000 + 400 * 24 * 3600]) {
  const item = { reminder_id: "r4", id: "e4",
    remind_at: at };
  assert.strictEqual(
    remindCancelUndoPlan(item, now).undo, null, at);
  assert.ok(remindCancelConfirmText(item, now)
    .includes("cannot be undone"), at);
}
// Junk never restores and still asks, generically.
for (const bad of [null, undefined, "x", 7, {},
    { reminder_id: "r 5", id: "e5",
      remind_at: now / 1000 + 3600 },
    { reminder_id: "r5", id: "e5",
      remind_at: "soon" }]) {
  assert.strictEqual(
    remindCancelUndoPlan(bad, now).undo, null, bad);
  const j = remindCancelConfirmText(bad, now);
  assert.ok(j.includes("Cancel this reminder?"), j);
  assert.ok(j.includes("cannot be undone"), j);
}
// Junk clock never restores.
assert.strictEqual(
  remindCancelUndoPlan(live, NaN).undo, null);
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_both_uis(self):
        for name, source in (
                ("app.js", JS),
                ("console", web_mod._CONSOLE_PAGE)):
            # Confirm through the pure text before the
            # cancel request is sent.
            confirm_at = source.find(
                "remindCancelConfirmText(")
            cancel_at = source.find(
                '"/console/reminders/cancel"')
            self.assertGreater(confirm_at, -1, name)
            self.assertGreater(cancel_at, confirm_at, name)
            # Row button passes the whole item, so the
            # fate/undo plan has entry + time.
            self.assertIn("cancelReminder(item)", source,
                          name)
            # Undo door re-sets through the set endpoint
            # and is focus-tagged like other row doors.
            self.assertIn("undoCancelReminder", source,
                          name)
            self.assertIn("lastCancelledReminder", source,
                          name)
            self.assertIn('"undo"', source, name)


if __name__ == "__main__":
    unittest.main()
