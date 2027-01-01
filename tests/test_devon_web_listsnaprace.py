"""Devon web stale sync snapshot race (favourites /
recents / emoji recents).

Before: favourites, recents and emoji recents arrived
in the transcript-sync snapshot with no server
revision and their bases were applied
unconditionally. A slow sync begun before the user
pinned/unpinned a place (or cleared recents, or
picked an emoji) could settle after that change had
flushed and landed: the base regressed to the older
snapshot, the queued op was already gone, and the
pin vanished (or the unpin/clear resurrected, or the
emoji order reverted) with the stored list rewritten
to match. After: the pure syncsnap plan covers these
kinds too -- every local record and every flush
settle bumps its kind's counter, sync captures the
counters when it begins, and a kind's snapshot
applies only if no mutation of that kind began since
capture; a stale snapshot still renders and flushes
queued ops.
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
// All six revision-less snapshot kinds are covered.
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
// A pin toggle (and its flush settle) after the sync
// began makes that sync's favourites stale, while
// recents/emoji still apply.
mut = syncSnapBumpPlan(mut, "favourites");
mut = syncSnapBumpPlan(mut, "favourites");
assert.deepStrictEqual(
  syncSnapSyncApplyPlan(mut, snap, "favourites"),
  { apply: false });
assert.deepStrictEqual(
  syncSnapSyncApplyPlan(mut, snap, "recents"),
  { apply: true });
assert.deepStrictEqual(
  syncSnapSyncApplyPlan(mut, snap, "emoji"),
  { apply: true });
// A recents clear and an emoji pick likewise stale
// only their own kind.
mut = syncSnapBumpPlan(mut, "recents");
mut = syncSnapBumpPlan(mut, "emoji");
assert.deepStrictEqual(
  syncSnapSyncApplyPlan(mut, snap, "recents"),
  { apply: false });
assert.deepStrictEqual(
  syncSnapSyncApplyPlan(mut, snap, "emoji"),
  { apply: false });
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
  syncSnapSyncApplyPlan(mut, null, "favourites"),
  { apply: false });
assert.deepStrictEqual(
  syncSnapSyncApplyPlan(mut,
    { favourites: "1" }, "favourites"),
  { apply: false });
assert.deepStrictEqual(
  syncSnapBumpPlan(mut, "bogus"), mut);
assert.deepStrictEqual(
  syncSnapSnapshotPlan(
    { favourites: -1, recents: 1.5, emoji: "x" }),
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
            for kind in ("favourites", "recents",
                         "emoji"):
                self.assertIn(
                    'syncSnapBump("' + kind + '")', source)
            # NoteSync doors guard on the captured snap.
            self.assertIn(
                "function favouritesNoteSync(rawHashes, "
                "snap)", source)
            self.assertIn(
                "function recentsNoteSync(rawHashes, snap)",
                source)
            self.assertIn(
                "function emojiRecentsNoteSync(raw, snap)",
                source)
            for kind in ("favourites", "recents",
                         "emoji"):
                self.assertIn(
                    '"' + kind + '").apply', source)
            # Merge threads the captured snapshot through.
            self.assertIn("favouritesNoteSync("
                          "favouritesRaw", source)
            self.assertIn("syncSnap)", source)


if __name__ == "__main__":
    unittest.main()
