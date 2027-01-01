"""Devon web stale sync snapshot race (preferences /
notify want / current place).

Before: preferences, the notification want and the
current place arrived in the transcript-sync snapshot
with no server revision and were applied
unconditionally. A slow sync begun before the user
changed theme (or the notify want, or moved place)
could settle after that change had flushed and landed:
the base regressed to the older snapshot, the queued
op was already gone, and theme/text-size/audio-speed
(or the notify want, or the elsewhere place) visibly
reverted, with the legacy keys rewritten to match.
After: a pure syncsnap plan -- every local record and
every flush settle bumps its kind's counter, sync
captures the counters when it begins (epoch refetch
captures fresh), and a kind's snapshot applies only
if no mutation of that kind began since capture.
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
        block_app = _extract(JS, "syncsnap")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "syncsnap")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
// No mutation since capture: snapshot applies.
let mut = { preferences: 0, notify: 0, place: 0 };
let snap = syncSnapSnapshotPlan(mut);
assert.deepStrictEqual(snap,
  { preferences: 0, notify: 0, place: 0,
    favourites: 0, recents: 0, emoji: 0,
    read: 0, outbox: 0, undelivered: 0,
    presence: 0, typing: 0, recording: 0,
    dictating: 0 });
for (const kind of syncSnapKinds()) {
  assert.deepStrictEqual(
    syncSnapSyncApplyPlan(mut, snap, kind),
    { apply: true }, kind);
}
// A theme record (and its flush settle) after the
// sync began makes that sync's preferences stale,
// while other kinds still apply.
mut = syncSnapBumpPlan(mut, "preferences");
mut = syncSnapBumpPlan(mut, "preferences");
assert.deepStrictEqual(
  syncSnapSyncApplyPlan(mut, snap, "preferences"),
  { apply: false });
assert.deepStrictEqual(
  syncSnapSyncApplyPlan(mut, snap, "notify"),
  { apply: true });
assert.deepStrictEqual(
  syncSnapSyncApplyPlan(mut, snap, "place"),
  { apply: true });
// A fresh sync captures the newer counters and
// applies again -- stale never wedges the next sync.
snap = syncSnapSnapshotPlan(mut);
assert.deepStrictEqual(
  syncSnapSyncApplyPlan(mut, snap, "preferences"),
  { apply: true });
// Junk kinds/snapshots/generations never apply and
// never wedge: bump ignores junk kinds, snapshot
// cleans junk counters to zero.
assert.deepStrictEqual(
  syncSnapSyncApplyPlan(mut, snap, "bogus"),
  { apply: false });
assert.deepStrictEqual(
  syncSnapSyncApplyPlan(mut, null, "place"),
  { apply: false });
assert.deepStrictEqual(
  syncSnapSyncApplyPlan(mut,
    { place: "1" }, "place"),
  { apply: false });
assert.deepStrictEqual(
  syncSnapBumpPlan(mut, "bogus"), mut);
assert.deepStrictEqual(
  syncSnapSnapshotPlan(
    { preferences: -1, notify: 1.5, place: "x" }),
  { preferences: 0, notify: 0, place: 0,
    favourites: 0, recents: 0, emoji: 0,
    read: 0, outbox: 0, undelivered: 0,
    presence: 0, typing: 0, recording: 0,
    dictating: 0 });
assert.deepStrictEqual(syncSnapSnapshotPlan(null),
  { preferences: 0, notify: 0, place: 0,
    favourites: 0, recents: 0, emoji: 0,
    read: 0, outbox: 0, undelivered: 0,
    presence: 0, typing: 0, recording: 0,
    dictating: 0 });
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_both_uis(self):
        for source in (JS, web_mod._CONSOLE_PAGE):
            # Every local record and flush settle bumps.
            self.assertIn(
                'syncSnapBump("preferences")', source)
            self.assertIn(
                'syncSnapBump("notify")', source)
            self.assertIn(
                'syncSnapBump("place")', source)
            # NoteSync doors guard on the captured snap.
            self.assertIn(
                "function preferencesNoteSync(raw, snap)",
                source)
            self.assertIn(
                "function notifyWantNoteSync(raw, snap)",
                source)
            self.assertIn(
                "function placeNoteSync(raw, snap)",
                source)
            self.assertIn("syncSnapSyncApplyPlan(",
                          source)
            # Sync captures at begin; epoch refetch
            # captures fresh.
            self.assertGreaterEqual(
                source.count(
                    "syncSnapSnapshotPlan("
                    "syncSnapMutations)"), 2)


if __name__ == "__main__":
    unittest.main()
