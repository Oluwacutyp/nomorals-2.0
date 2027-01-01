"""Devon web stale sync snapshot race (presence /
typing / recording / dictating).

Before: presence and the owner typing/recording/
dictating activity lists arrived in the transcript-sync
snapshot with no server revision and were applied
unconditionally. A slow sync begun before the user
renamed this device (or stopped typing/recording/
dictating here, whose post returned the fresher list)
could settle after that post landed: the device name
reverted in Devices and every name row, this device
read last-seen instead of online, and a stopped
activity resurrected -- or a started one vanished --
until the next beat. After: the pure syncsnap plan
covers these kinds too -- every rename and every
beat/post settle bumps its kind's counter, sync
captures the counters when it begins, and a kind's
snapshot applies only if no mutation of that kind
began since capture; a stale snapshot still renders
the kept list (and presence still beats), and a first
sync still seeds an undefined base (beats are blocked
until seeding, so seeding cannot regress a landed
change).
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
// All thirteen revision-less snapshot kinds covered.
assert.deepStrictEqual(syncSnapKinds(),
  ["preferences", "notify", "place",
   "favourites", "recents", "emoji",
   "read", "outbox", "undelivered",
   "presence", "typing", "recording",
   "dictating"]);
let mut = syncSnapSnapshotPlan(null);
assert.deepStrictEqual(mut,
  { preferences: 0, notify: 0, place: 0,
    favourites: 0, recents: 0, emoji: 0,
    read: 0, outbox: 0, undelivered: 0,
    presence: 0, typing: 0, recording: 0,
    dictating: 0 });
let snap = syncSnapSnapshotPlan(mut);
for (const kind of syncSnapKinds()) {
  assert.deepStrictEqual(
    syncSnapSyncApplyPlan(mut, snap, kind),
    { apply: true }, kind);
}
// Renaming this device (record + beat settle) after
// the sync began makes that sync's presence stale,
// while the activity kinds still apply.
mut = syncSnapBumpPlan(mut, "presence");
mut = syncSnapBumpPlan(mut, "presence");
assert.deepStrictEqual(
  syncSnapSyncApplyPlan(mut, snap, "presence"),
  { apply: false });
for (const kind of ["typing", "recording",
                    "dictating"]) {
  assert.deepStrictEqual(
    syncSnapSyncApplyPlan(mut, snap, kind),
    { apply: true }, kind);
}
// Stopping typing/recording/dictating here likewise
// stales only its own kind.
mut = syncSnapBumpPlan(mut, "typing");
mut = syncSnapBumpPlan(mut, "recording");
mut = syncSnapBumpPlan(mut, "dictating");
for (const kind of ["typing", "recording",
                    "dictating"]) {
  assert.deepStrictEqual(
    syncSnapSyncApplyPlan(mut, snap, kind),
    { apply: false }, kind);
}
assert.deepStrictEqual(
  syncSnapSyncApplyPlan(mut, snap, "preferences"),
  { apply: true });
// A fresh sync captures the newer counters and
// applies again -- stale never wedges the next sync.
snap = syncSnapSnapshotPlan(mut);
for (const kind of syncSnapKinds()) {
  assert.deepStrictEqual(
    syncSnapSyncApplyPlan(mut, snap, kind),
    { apply: true }, kind);
}
// Junk kinds/snapshots/generations never apply and
// never wedge.
assert.deepStrictEqual(
  syncSnapSyncApplyPlan(mut, snap, "bogus"),
  { apply: false });
assert.deepStrictEqual(
  syncSnapSyncApplyPlan(mut, null, "presence"),
  { apply: false });
assert.deepStrictEqual(
  syncSnapSyncApplyPlan(mut,
    { presence: "1" }, "presence"),
  { apply: false });
assert.deepStrictEqual(
  syncSnapBumpPlan(mut, "bogus"), mut);
assert.deepStrictEqual(
  syncSnapSnapshotPlan(
    { presence: -1, typing: 1.5,
      recording: "x", dictating: null }),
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
            # Every rename and beat/post settle bumps.
            for kind in ("presence", "typing",
                         "recording", "dictating"):
                self.assertIn(
                    'syncSnapBump("' + kind + '")', source)
            # NoteSync doors guard on the captured snap,
            # seeding only an undefined base when stale.
            self.assertIn(
                "function presenceNoteSync(raw, snap)",
                source)
            self.assertIn(
                "function ownerTypingNoteSync(raw, snap)",
                source)
            self.assertIn(
                "function ownerRecordingNoteSync("
                "raw, snap)", source)
            self.assertIn(
                "function ownerDictatingNoteSync("
                "raw, snap)", source)
            for kind in ("presence", "typing",
                         "recording", "dictating"):
                self.assertIn(
                    '"' + kind + '").apply', source)
            self.assertIn("presenceSynced !== undefined",
                          source)
            self.assertIn(
                "ownerTypingSynced !== undefined", source)
            self.assertIn(
                "ownerRecordingSynced !== undefined",
                source)
            self.assertIn(
                "ownerDictatingSynced !== undefined",
                source)
            # Merge threads the captured snapshot through.
            self.assertIn("presenceNoteSync(presenceRaw",
                          source)
            self.assertIn(
                "ownerTypingNoteSync(ownerTypingRaw",
                source)
            self.assertIn("syncSnap)", source)


if __name__ == "__main__":
    unittest.main()
