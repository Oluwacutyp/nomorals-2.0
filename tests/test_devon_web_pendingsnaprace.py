"""Devon web stale sync snapshot race (read seq /
outbox / undelivered).

Before: the read seq, synced outbox preview and
synced undelivered preview arrived in the
transcript-sync snapshot with no server revision and
their bases were applied unconditionally. A slow sync
begun before the user read further (or cancelled a
queued send, or dismissed an undelivered note) could
settle after that change had flushed and landed: the
read base regressed below the legacy keys and unread
resurrected, and the cancelled/resolved preview
resurrected in the pending panels, with the queued op
already gone. After: the pure syncsnap plan covers
these kinds too -- every local record and every flush
settle bumps its kind's counter, sync captures the
counters when it begins, and a kind's snapshot applies
only if no mutation of that kind began since capture;
a stale snapshot still renders and flushes queued ops,
and a first sync still seeds an undefined base (the
queued op cannot have flushed before seeding, so
seeding cannot regress a landed change).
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
// All nine revision-less snapshot kinds are covered.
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
// Reading further (record + flush settle) after the
// sync began makes that sync's read seq stale, while
// outbox/undelivered still apply.
mut = syncSnapBumpPlan(mut, "read");
mut = syncSnapBumpPlan(mut, "read");
assert.deepStrictEqual(
  syncSnapSyncApplyPlan(mut, snap, "read"),
  { apply: false });
assert.deepStrictEqual(
  syncSnapSyncApplyPlan(mut, snap, "outbox"),
  { apply: true });
assert.deepStrictEqual(
  syncSnapSyncApplyPlan(mut, snap, "undelivered"),
  { apply: true });
// A queued-send cancel and an undelivered dismiss
// likewise stale only their own kind.
mut = syncSnapBumpPlan(mut, "outbox");
mut = syncSnapBumpPlan(mut, "undelivered");
assert.deepStrictEqual(
  syncSnapSyncApplyPlan(mut, snap, "outbox"),
  { apply: false });
assert.deepStrictEqual(
  syncSnapSyncApplyPlan(mut, snap, "undelivered"),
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
  syncSnapSyncApplyPlan(mut, null, "read"),
  { apply: false });
assert.deepStrictEqual(
  syncSnapSyncApplyPlan(mut,
    { read: "1" }, "read"),
  { apply: false });
assert.deepStrictEqual(
  syncSnapBumpPlan(mut, "bogus"), mut);
assert.deepStrictEqual(
  syncSnapSnapshotPlan(
    { read: -1, outbox: 1.5, undelivered: "x" }),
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
            for kind in ("read", "outbox",
                         "undelivered"):
                self.assertIn(
                    'syncSnapBump("' + kind + '")', source)
            # NoteSync doors guard on the captured snap,
            # seeding only an undefined base when stale.
            self.assertIn(
                "function readSeqNoteSync(raw, snap)",
                source)
            self.assertIn(
                "function outboxSyncNoteSync(itemsRaw,",
                source)
            self.assertIn(
                "function undeliveredSyncNoteSync("
                "itemsRaw, resolvedRaw, snap)", source)
            for kind in ("read", "outbox",
                         "undelivered"):
                self.assertIn(
                    '"' + kind + '").apply', source)
            self.assertIn("readSeqBase !== undefined",
                          source)
            self.assertIn("outboxSyncBase !== undefined",
                          source)
            self.assertIn(
                "undeliveredSyncBase !== undefined",
                source)
            # Merge threads the captured snapshot through.
            self.assertIn("readSeqNoteSync(readRaw",
                          source)
            self.assertIn("syncSnap)", source)


if __name__ == "__main__":
    unittest.main()
