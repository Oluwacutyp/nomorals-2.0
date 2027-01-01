"""Devon web stale sync mark-list snapshot race.

Before: pins/reactions/saved/reminders arrived in the
transcript-sync snapshot and were applied unconditionally,
and each mark mutation settle applied its returned list
unconditionally. A slow sync begun before a reminder
cancel could settle after it and resurrect the cancelled
reminder (inviting a second cancel); a sync begun before
a pin/save/react/reminder-set could settle after it and
drop the new mark; reordered mutation responses could
apply an older list over a newer one. After: every mark
mutation bumps its kind's counter, sync captures the
counters when it begins and applies a kind's list only
if no mutation of that kind began since, and a mutation
settle applies its list only if no newer mutation of
that kind began -- otherwise it refreshes fresh instead
of applying a stale snapshot.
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
        block_app = _extract(JS, "marklist")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "marklist")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
// A sync begun before any mutation applies every kind.
let mut = { pin: 0, react: 0, saved: 0, remind: 0 };
let snap = markListSnapshotPlan(mut);
for (const kind of ["pin", "react", "saved", "remind"])
  assert.strictEqual(
    markListSyncApplyPlan(mut, snap, kind).apply, true);
// Cancel a reminder while that sync is in flight: its
// stale reminder list must not resurrect the cancelled
// reminder, while untouched kinds still apply.
mut = markListBumpPlan(mut, "remind");
assert.strictEqual(
  markListSyncApplyPlan(mut, snap, "remind").apply,
  false);
assert.strictEqual(
  markListSyncApplyPlan(mut, snap, "pin").apply, true);
// A fresh sync begun after the cancel applies again.
snap = markListSnapshotPlan(mut);
assert.strictEqual(
  markListSyncApplyPlan(mut, snap, "remind").apply,
  true);
// A mutation settle with no newer same-kind mutation
// applies; one superseded by a newer same-kind mutation
// (reordered responses) must not apply its stale list,
// while a different kind's mutation does not supersede.
let m2 = markListBumpPlan(
  { pin: 0, react: 0, saved: 0, remind: 0 }, "pin");
const older = m2.pin;
assert.strictEqual(
  markListMutationSettlePlan(m2, "pin", older).apply,
  true);
m2 = markListBumpPlan(m2, "saved");
assert.strictEqual(
  markListMutationSettlePlan(m2, "pin", older).apply,
  true);
m2 = markListBumpPlan(m2, "pin");
assert.strictEqual(
  markListMutationSettlePlan(m2, "pin", older).apply,
  false);
// Clear-everywhere bumps every kind, so a sync begun
// before the clear cannot resurrect any mark list.
let m3 = { pin: 1, react: 2, saved: 3, remind: 4 };
const beforeClear = markListSnapshotPlan(m3);
m3 = markListBumpAllPlan(m3);
for (const kind of ["pin", "react", "saved", "remind"])
  assert.strictEqual(
    markListSyncApplyPlan(m3, beforeClear, kind).apply,
    false, kind);
// Junk kinds/generations never apply and never wedge.
for (const junk of [null, undefined, "x", -1, 1.5, {}]) {
  assert.strictEqual(
    markListMutationSettlePlan(m2, "pin", junk).apply,
    false, String(junk));
}
assert.strictEqual(
  markListSyncApplyPlan(m2, null, "pin").apply, false);
assert.strictEqual(
  markListSyncApplyPlan(m2, snap, "bogus").apply, false);
assert.strictEqual(
  markListMutationSettlePlan(m2, "bogus", 1).apply,
  false);
assert.deepStrictEqual(
  markListBumpPlan(null, "pin"),
  { pin: 1, react: 0, saved: 0, remind: 0 });
assert.deepStrictEqual(
  markListBumpPlan(m2, "bogus"), m2);
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_both_uis(self):
        for source in (JS, web_mod._CONSOLE_PAGE):
            # Sync captures a snapshot and guards all four
            # mark lists; all six mutation doors bump and
            # guard their settle; clear bumps every kind.
            self.assertGreaterEqual(
                source.count("markListSnapshotPlan("), 2)
            self.assertGreaterEqual(
                source.count("markListSyncApplyPlan("), 5)
            self.assertGreaterEqual(
                source.count("markListBumpPlan("), 7)
            self.assertGreaterEqual(
                source.count(
                    "markListMutationSettlePlan("), 7)
            self.assertGreaterEqual(
                source.count("markListBumpAllPlan("), 2)


if __name__ == "__main__":
    unittest.main()
