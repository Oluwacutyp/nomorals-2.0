"""Devon web duplicate snapshot newest-wins tails.

Consol69 healed saved/outbox/undelivered
duplicates, but pin/reaction/reminder/scheduled
snapshots still kept the FIRST duplicate row in
both UIs, and pin/reaction snapshots never even
carried their pinned_ts/reacted_ts (reminder and
scheduled created_ts rode the wire but the browser
cleaners dropped it): a stale deleted pin blocked
the honest pin, a stale reaction blocked its
replacement, a stale reminder/scheduled row
blocked the newer due time/text.

After: snapshots carry their record timestamp
(past-bounded), cleaners preserve it, and
duplicate ids keep the newest row; an older
duplicate never overwrites. Future timestamps
never win. Landed not live.
"""
import json
import pathlib
import re
import shutil
import subprocess
import tempfile
import time
import unittest

from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import WebAdapter

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE
NAMES = ("scheduled", "pins", "remind",
         "reactions")
OLD = 1700000000
NEW = 1767225600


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
const OLD = 1700000000, NEW = 1767225600;
blocks.forEach(function (block) {
  const p = new Function(block +
    "; return {scheduledCleanList:" +
    " scheduledCleanList, cleanPins: cleanPins," +
    " cleanReminders: cleanReminders," +
    " cleanReactions: cleanReactions};")();
  const mode = process.argv[1];
  const pinOld = {id: "e1", deleted: true, seq: 1,
    pinned_ts: OLD};
  const pinNew = {id: "e1", role: "you",
    text: "honest", seq: 1, pinned_ts: NEW};
  const reactOld = {id: "e1", emoji: "👍", seq: 1,
    reacted_ts: OLD};
  const reactNew = {id: "e1", emoji: "🔥", seq: 1,
    reacted_ts: NEW};
  const remOld = {reminder_id: "r1", id: "e1",
    remind_at: NEW + 86400, role: "you",
    text: "stale", created_ts: OLD};
  const remNew = {reminder_id: "r1", id: "e1",
    remind_at: NEW, role: "you", text: "newer",
    created_ts: NEW - 3600};
  const schedOld = {id: "s1", text: "stale",
    send_at: NEW + 86400, created_ts: OLD};
  const schedNew = {id: "s1", text: "newer",
    send_at: NEW, created_ts: NEW - 3600};
  let pins, reacts, rems, scheds;
  if (mode === "newest") {
    pins = p.cleanPins([pinOld, pinNew]);
    reacts = p.cleanReactions([reactOld, reactNew]);
    rems = p.cleanReminders([remOld, remNew]);
    scheds = p.scheduledCleanList(
      [schedOld, schedNew]);
  } else if (mode === "older") {
    pins = p.cleanPins([pinNew, pinOld]);
    reacts = p.cleanReactions([reactNew, reactOld]);
    rems = p.cleanReminders([remNew, remOld]);
    scheds = p.scheduledCleanList(
      [schedNew, schedOld]);
    const future = p.cleanPins([pinNew,
      {id: "e1", deleted: true, seq: 1,
       pinned_ts: 4102444799}]);
    assert.strictEqual(future[0].text, "honest");
  } else {
    throw new Error("bad mode " + mode);
  }
  assert.strictEqual(pins.length, 1);
  assert.strictEqual(pins[0].text, "honest");
  assert.strictEqual(pins[0].pinned_ts, NEW);
  assert.strictEqual(reacts.length, 1);
  assert.strictEqual(reacts[0].emoji, "🔥");
  assert.strictEqual(reacts[0].reacted_ts, NEW);
  assert.strictEqual(rems.length, 1);
  assert.strictEqual(rems[0].text, "newer");
  assert.strictEqual(rems[0].created_ts, NEW - 3600);
  assert.strictEqual(scheds.length, 1);
  assert.strictEqual(scheds[0].text, "newer");
  assert.strictEqual(scheds[0].created_ts, NEW - 3600);
});
"""


class DupNewest2Tests(unittest.TestCase):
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

    def test_duplicate_snapshot_newest_wins(self):
        self._run("newest")

    def test_older_snapshot_never_overwrites(self):
        self._run("older")

    def test_server_snapshots_carry_record_ts(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(tmp.name)
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token="t",
            transcript_dir=str(root),
            media_dir=str(root))
        adapter._handler = lambda message: None
        entry = adapter.record_transcript("you", "hi")
        now = time.time()
        adapter._pins = [{
            "id": entry["id"], "seq": 1,
            "pinned_ts": now}]
        adapter._reactions = [{
            "id": entry["id"], "seq": 1,
            "emoji": "🔥", "reacted_ts": now}]
        pins = adapter._pin_snapshots_locked()
        self.assertAlmostEqual(
            pins[0]["pinned_ts"], now, delta=2)
        reacts = adapter._reaction_snapshots_locked()
        self.assertAlmostEqual(
            reacts[0]["reacted_ts"], now, delta=2)
        # Saved/reminder snapshots must not gain a
        # pinned_ts from the shared pin helper.
        adapter._saved = [{
            "id": entry["id"], "seq": 1,
            "saved_ts": now}]
        saved = adapter._saved_snapshots_locked()
        self.assertNotIn("pinned_ts", saved[0])


if __name__ == "__main__":
    unittest.main()
