"""Devon web reminder snooze offers undo.

Before: Snooze +1h / tomorrow 9am moved a reminder on
one click with no undo and the original exact time kept
nowhere. A stray click beside Cancel lost a custom due
time; tomorrow-9am on a reminder set weeks out even
moved it earlier. Cancel (audit57) asks and offers undo;
snooze, the likelier stray click, offered neither.
After: a shared pure remindsnooze block plans an Undo
door that moves the same reminder back to exactly its
original time through the snooze endpoint, shown in the
panel even under filters/empty, expiring when the
original time passes. Junk never restores.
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
        block_app = _extract(JS, "remindsnooze")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "remindsnooze")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
const now = 1800000000000;
const live = { reminder_id: "remind-1", id: "e1",
  remind_at: now / 1000 + 86400 };
// Snoozed later: undo carries exact original time.
let plan = remindSnoozeUndoPlan(
  live, now + 90000000, now);
assert.deepStrictEqual(plan.undo,
  { reminder_id: "remind-1", id: "e1",
    remind_at: now / 1000 + 86400,
    snoozed_at: (now + 90000000) / 1000 });
// Snoozed earlier (tomorrow on a far-out reminder):
// undo still restores the original later time.
plan = remindSnoozeUndoPlan(
  { reminder_id: "r2", id: "e2",
    remind_at: now / 1000 + 30 * 86400 },
  now + 3600000, now);
assert.ok(plan.undo);
assert.strictEqual(plan.undo.remind_at,
  now / 1000 + 30 * 86400);
// Deleted/aged-out entry: the reminder record still
// exists, so moving it back still works.
plan = remindSnoozeUndoPlan(
  { reminder_id: "r3", id: "e3", deleted: true,
    remind_at: now / 1000 + 3600 },
  now + 7200000, now);
assert.ok(plan.undo);
// No move, past/too-close/too-far original, junk
// new time or clock: nothing to undo.
for (const [item, at, clock] of [
    [live, live.remind_at * 1000, now],
    [{ reminder_id: "r4", id: "e4",
       remind_at: now / 1000 - 60 },
     now + 3600000, now],
    [{ reminder_id: "r4", id: "e4",
       remind_at: now / 1000 + 2 },
     now + 3600000, now],
    [{ reminder_id: "r4", id: "e4",
       remind_at: now / 1000 + 400 * 86400 },
     now + 3600000, now],
    [live, NaN, now],
    [live, now + 3600000, NaN],
    [null, now + 3600000, now],
    [{ reminder_id: "r 5", id: "e5",
       remind_at: now / 1000 + 3600 },
     now + 7200000, now],
    [{ reminder_id: "r5", id: "e5",
       remind_at: "soon" },
     now + 7200000, now]]) {
  assert.strictEqual(
    remindSnoozeUndoPlan(item, at, clock).undo,
    null, JSON.stringify(item));
}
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
            # Snooze success records the undo plan and
            # the panel renders its door, focus-tagged.
            self.assertIn("remindSnoozeUndoPlan(", source,
                          name)
            self.assertIn("lastSnoozedReminder", source,
                          name)
            self.assertIn("undoSnoozeReminder", source,
                          name)
            self.assertIn('"undosnooze"', source, name)
            # Undo moves the same reminder back through
            # the snooze endpoint.
            undo_at = source.find("undoSnoozeReminder")
            snooze_at = source.find(
                '"/console/reminders/snooze"', undo_at)
            self.assertGreater(snooze_at, undo_at, name)


if __name__ == "__main__":
    unittest.main()
