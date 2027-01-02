"""Devon web duplicate-id newest-wins tails.

Presence dedupe keeps the newest heartbeat and a
duplicated transcript id keeps the higher-seq copy,
but every other duplicate-id cleaner kept the
FIRST row: a stale saved snapshot blocked the
newer save, a queued send's first copy blocked
its higher-attempts retry copy (backoff reset),
a stale failed-send blocked the later failure,
and on server load a squat pin/saved/favourite/
recent/emoji/reaction/delivered/scheduled/
reminder row with an old timestamp blocked the
honest newer record under the same id forever.

After: duplicate ids keep the newest row by the
timestamp/attempts/seq the row itself carries,
in both UIs and on server load. An older
duplicate never overwrites a newer row.
Landed not live.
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
NAMES = ("saved", "outbox", "outboxsync",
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
    " cleanOutbox: cleanOutbox," +
    " cleanSyncedOutbox: cleanSyncedOutbox," +
    " cleanSyncedUndelivered:" +
    " cleanSyncedUndelivered};")();
  const mode = process.argv[1];
  if (mode === "newest") {
    const saved = p.cleanSaved([
      {id: "sv1", role: "you", text: "stale",
       seq: 1, saved_ts: 1700000000},
      {id: "sv1", role: "you", text: "newer",
       seq: 1, saved_ts: 1767225600}]);
    assert.strictEqual(saved.length, 1);
    assert.strictEqual(saved[0].text, "newer");
    const local = p.cleanOutbox([
      {client_id: "ob1", attempts: 0,
       queued_ts: 1700000000000,
       payload: {text: "hi"}},
      {client_id: "ob1", attempts: 5,
       queued_ts: 1700000000000,
       payload: {text: "hi"}}]);
    assert.strictEqual(local.length, 1);
    assert.strictEqual(local[0].attempts, 5);
    const synced = p.cleanSyncedOutbox([
      {client_id: "ob2", preview: "hi",
       attempts: 0, queued_ts: 1700000000000},
      {client_id: "ob2", preview: "hi",
       attempts: 7, queued_ts: 1700000000000}]);
    assert.strictEqual(synced.length, 1);
    assert.strictEqual(synced[0].attempts, 7);
    const und = p.cleanSyncedUndelivered([
      {client_id: "un1", text: "stale",
       ts: 1700000000},
      {client_id: "un1", text: "newer",
       ts: 1767225600}]);
    assert.strictEqual(und.length, 1);
    assert.strictEqual(und[0].text, "newer");
  } else if (mode === "older") {
    const saved = p.cleanSaved([
      {id: "sv1", role: "you", text: "newer",
       seq: 1, saved_ts: 1767225600},
      {id: "sv1", role: "you", text: "stale",
       seq: 1, saved_ts: 1700000000}]);
    assert.strictEqual(saved[0].text, "newer");
    const synced = p.cleanSyncedOutbox([
      {client_id: "ob2", preview: "hi",
       attempts: 7, queued_ts: 1700000000000},
      {client_id: "ob2", preview: "hi",
       attempts: 0, queued_ts: 1700000000000}]);
    assert.strictEqual(synced[0].attempts, 7);
    const und = p.cleanSyncedUndelivered([
      {client_id: "un1", text: "newer",
       ts: 1767225600},
      {client_id: "un1", text: "stale",
       ts: 1700000000}]);
    assert.strictEqual(und[0].text, "newer");
  } else {
    throw new Error("bad mode " + mode);
  }
});
"""


class DupNewestTests(unittest.TestCase):
    def _run(self, mode):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        for marker in NAMES:
            self.assertEqual(_extract(JS, marker),
                             _extract(CONSOLE, marker),
                             marker)
        blocks = [
            _extract(JS, "reply-quote") + "\n" +
            "\n".join(_extract(JS, m) for m in NAMES),
            _extract(CONSOLE, "reply-quote") + "\n" +
            "\n".join(_extract(CONSOLE, m)
                      for m in NAMES)]
        proc = subprocess.run(
            ["node", "-e", SCRIPT, mode],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0,
                         proc.stderr + proc.stdout)

    def test_duplicate_newest_wins_both_uis(self):
        self._run("newest")

    def test_older_duplicate_never_overwrites(self):
        self._run("older")

    def test_server_load_duplicate_newest_wins(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(tmp.name)
        now = time.time()

        def adapter():
            made = WebAdapter(
                host="127.0.0.1", port=0, token="t",
                transcript_dir=str(root),
                media_dir=str(root))
            made._handler = lambda message: None
            return made

        first = adapter()
        entry = first.record_transcript("you", "orig")
        store = json.loads(
            (root / "transcript.json").read_text())
        store["pins"] = [
            {"id": entry["id"], "seq": 1,
             "pinned_ts": now - 100000},
            {"id": entry["id"], "seq": 1,
             "pinned_ts": now}]
        store["saved"] = [
            {"id": entry["id"], "seq": 1,
             "saved_ts": now},
            {"id": entry["id"], "seq": 1,
             "saved_ts": now - 100000}]
        store["reactions"] = [
            {"id": entry["id"], "seq": 1,
             "emoji": "👍", "reacted_ts": now - 100000},
            {"id": entry["id"], "seq": 1,
             "emoji": "🔥", "reacted_ts": now}]
        store["delivered"] = [
            {"client_id": "send1",
             "entry_id": entry["id"], "seq": 1,
             "ts": now - 100000},
            {"client_id": "send1",
             "entry_id": entry["id"], "seq": 1,
             "ts": now}]
        store["outbox_items"] = [
            {"client_id": "ob1", "preview": "hi",
             "attempts": 0,
             "queued_ts": (now - 1000) * 1000},
            {"client_id": "ob1", "preview": "hi",
             "attempts": 9,
             "queued_ts": (now - 1000) * 1000}]
        store["undelivered_items"] = [
            {"client_id": "un1", "text": "stale",
             "ts": now - 100000},
            {"client_id": "un1", "text": "newer",
             "ts": now}]
        (root / "transcript.json").write_text(
            json.dumps(store))
        healed = adapter()
        self.assertEqual(len(healed._pins), 1)
        self.assertAlmostEqual(
            healed._pins[0]["pinned_ts"], now, delta=2)
        self.assertEqual(len(healed._saved), 1)
        self.assertAlmostEqual(
            healed._saved[0]["saved_ts"], now, delta=2)
        self.assertEqual(len(healed._reactions), 1)
        self.assertEqual(
            healed._reactions[0]["emoji"], "🔥")
        self.assertEqual(len(healed._delivered), 1)
        self.assertAlmostEqual(
            healed._delivered[0]["ts"], now, delta=2)
        self.assertEqual(len(healed._outbox_items), 1)
        self.assertEqual(
            healed._outbox_items[0]["attempts"], 9)
        self.assertEqual(
            len(healed._undelivered_items), 1)
        self.assertEqual(
            healed._undelivered_items[0]["text"],
            "newer")


if __name__ == "__main__":
    unittest.main()
