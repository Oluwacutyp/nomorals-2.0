"""Devon web cap-before-sort tails, part 2.

Register/set paths sort before capping: synced
outbox by queued_ts, undelivered by ts, saved
snapshots newest saved first, reactions oldest
entry first, favourites/recents/emoji most
recent first, pins oldest pin first. But the
browser cleaners and the server load path capped
in input order, so a shuffled persisted/synced
list full of late rows evicted the earliest
queued/failed send, the newest saved message,
the oldest reaction, and the most recent
place/emoji from both UIs / the store.

After: every consumer cleans the whole list,
sorts by its own order, and caps survivors;
honest over-cap rows still cap in that order.
Landed not live.
"""
import json
import pathlib
import re
import shutil
import subprocess
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE
NAMES = ("saved", "reactions", "outboxsync",
         "undelivered-panel")


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


SCRIPT = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const assert = require("assert");
blocks.forEach(function (block) {
  const p = new Function(block +
    "; return {cleanSaved: cleanSaved," +
    " cleanReactions: cleanReactions," +
    " cleanSyncedOutbox: cleanSyncedOutbox," +
    " cleanSyncedUndelivered:" +
    " cleanSyncedUndelivered};")();
  const mode = process.argv[1];
  if (mode === "order") {
    const oldSaved = Array.from({length: 200},
      (_, i) => ({id: "sv" + i, role: "you",
        text: "old " + i, seq: i + 1,
        saved_ts: 1700000000 + i}));
    const newSaved = {id: "sv-new", role: "you",
      text: "newest", seq: 999,
      saved_ts: 1767225600};
    const saved = p.cleanSaved(
      oldSaved.concat([newSaved]));
    assert.strictEqual(saved.length, 200);
    assert.strictEqual(saved[0].id, "sv-new");
    assert.strictEqual(saved[199].id, "sv1");
    const lateReact = Array.from({length: 500},
      (_, i) => ({id: "re" + i, emoji: "👍",
        seq: 1000 + i}));
    const firstReact = {id: "re-first",
      emoji: "🔥", seq: 1};
    const reacts = p.cleanReactions(
      lateReact.concat([firstReact]));
    assert.strictEqual(reacts.length, 500);
    assert.strictEqual(reacts[0].id, "re-first");
    assert.strictEqual(reacts[499].id, "re498");
    const lateOut = Array.from({length: 60},
      (_, i) => ({client_id: "ob" + i,
        preview: "late " + i,
        queued_ts: 1767225600000 + i * 1000}));
    const headOut = {client_id: "ob-head",
      preview: "head", queued_ts: 1700000000000};
    const out = p.cleanSyncedOutbox(
      lateOut.concat([headOut]));
    assert.strictEqual(out.length, 60);
    assert.strictEqual(out[0].client_id, "ob-head");
    assert.strictEqual(out[59].client_id, "ob58");
    const lateUnd = Array.from({length: 60},
      (_, i) => ({client_id: "un" + i,
        text: "late " + i,
        ts: 1767225600 - 100000 + i}));
    const firstUnd = {client_id: "un-first",
      text: "first", ts: 1700000000};
    const und = p.cleanSyncedUndelivered(
      lateUnd.concat([firstUnd]));
    assert.strictEqual(und.length, 60);
    assert.strictEqual(und[0].client_id, "un-first");
    assert.strictEqual(und[59].client_id, "un58");
  } else if (mode === "honestcap") {
    const manySaved = Array.from({length: 202},
      (_, i) => ({id: "sv" + i, role: "you",
        text: "m" + i, seq: i + 1,
        saved_ts: 1700000000 + i}));
    assert.deepStrictEqual(
      p.cleanSaved(manySaved).map(x => x.id),
      manySaved.slice(2).reverse()
        .map(x => x.id));
    const manyOut = Array.from({length: 62},
      (_, i) => ({client_id: "ob" + i,
        preview: "m" + i,
        queued_ts: 1700000000000 + i * 1000}));
    assert.deepStrictEqual(
      p.cleanSyncedOutbox(
        manyOut.slice().reverse())
        .map(x => x.client_id),
      manyOut.slice(0, 60).map(x => x.client_id));
  } else {
    throw new Error("bad mode " + mode);
  }
});
console.log("ok");
"""


class SortCapHeal2Tests(unittest.TestCase):
    def _run(self, mode):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        for marker in NAMES:
            self.assertEqual(_extract(JS, marker),
                             _extract(CONSOLE, marker),
                             marker)
        blocks = [
            "\n".join(_extract(JS, m) for m in NAMES),
            "\n".join(_extract(CONSOLE, m)
                      for m in NAMES)]
        proc = subprocess.run(
            ["node", "-e", SCRIPT, mode],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0,
                         proc.stderr + proc.stdout)

    def test_order_survives_cap_both_uis(self):
        self._run("order")

    def test_honest_cap_order_unchanged(self):
        self._run("honestcap")

    def test_server_load_sort_before_cap(self):
        late_out = [{"client_id": "ob%d" % i,
                     "preview": "late",
                     "queued_ts": 1767225600000 + i}
                    for i in range(60)]
        head = {"client_id": "ob-head",
                "preview": "head",
                "queued_ts": 1700000000000}
        cleaned = web_mod._clean_synced_outbox(
            late_out + [head])
        self.assertEqual(cleaned[0]["client_id"],
                         "ob-head")
        late_und = [{"client_id": "un%d" % i,
                     "text": "late",
                     "ts": 1700100000 + i}
                    for i in range(60)]
        first = {"client_id": "un-first",
                 "text": "first", "ts": 1700000000}
        cleaned = web_mod._clean_synced_undelivered(
            late_und + [first])
        self.assertEqual(cleaned[0]["client_id"],
                         "un-first")


if __name__ == "__main__":
    unittest.main()
