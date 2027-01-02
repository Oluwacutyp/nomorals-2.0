"""Devon web FIFO/tombstone cap-order tails.

The synced outbox sorts earliest-queued first
before its cap and the server register drops the
oldest cancel/resolve tombstone first, but the
local outbox cleaner capped in input order (a
shuffled persisted queue evicted its head, the
send that must retry first), the browser
cancel/resolve cleaners kept the FIRST 500 ids
(the newest tombstone, appended last, was
evicted, so a cancelled send could resurrect),
and the server load kept the first 500
tombstones and the last 500 delivered records
in input order (the newest tombstone and the
newest exactly-once proof were evicted behind
ancient rows).

After: local outbox sorts by queued_ts before
the cap like the synced preview; tombstone
cleaners keep the newest 500 (last occurrence
wins); server load keeps the newest tombstones
and sorts delivered by seq/ts before keeping
the newest 500. Honest over-cap still caps.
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
NAMES = ("outbox", "outboxsync",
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
    "; return {cleanOutbox: cleanOutbox," +
    " cleanOutboxCancelled:" +
    " cleanOutboxCancelled," +
    " cleanUndeliveredResolved:" +
    " cleanUndeliveredResolved};")();
  const mode = process.argv[1];
  if (mode === "order") {
    const late = Array.from({length: 20},
      (_, i) => ({client_id: "q" + i,
        label: "late " + i, attempts: 0,
        queued_ts: 1767225600000 + i * 1000,
        payload: {text: "late " + i}}));
    const head = {client_id: "q-head",
      label: "head", attempts: 0,
      queued_ts: 1700000000000,
      payload: {text: "head"}};
    const queue = p.cleanOutbox(
      late.concat([head]));
    assert.strictEqual(queue.length, 20);
    assert.strictEqual(queue[0].client_id,
      "q-head");
    assert.strictEqual(queue[19].client_id, "q18");
    const oldIds = Array.from({length: 500},
      (_, i) => "old-" + i);
    const cancelled = p.cleanOutboxCancelled(
      oldIds.concat(["new-cancel"]));
    assert.strictEqual(cancelled.length, 500);
    assert.strictEqual(cancelled[499],
      "new-cancel");
    assert.strictEqual(cancelled[0], "old-1");
    const resolved = p.cleanUndeliveredResolved(
      oldIds.concat(["new-resolve"]));
    assert.strictEqual(resolved.length, 500);
    assert.strictEqual(resolved[499],
      "new-resolve");
    assert.strictEqual(resolved[0], "old-1");
  } else if (mode === "honestcap") {
    const many = Array.from({length: 22},
      (_, i) => ({client_id: "q" + i,
        label: "m" + i, attempts: 0,
        queued_ts: 1700000000000 + i * 1000,
        payload: {text: "m" + i}}));
    assert.deepStrictEqual(
      p.cleanOutbox(many.slice().reverse())
        .map(x => x.client_id),
      many.slice(0, 20).map(x => x.client_id));
    const ids = Array.from({length: 502},
      (_, i) => "id-" + i);
    assert.deepStrictEqual(
      p.cleanOutboxCancelled(ids), ids.slice(2));
    assert.deepStrictEqual(
      p.cleanUndeliveredResolved(ids),
      ids.slice(2));
  } else {
    throw new Error("bad mode " + mode);
  }
});
console.log("ok");
"""


class FifoCapHealTests(unittest.TestCase):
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

    def test_fifo_order_survives_cap_both_uis(self):
        self._run("order")

    def test_honest_cap_order_unchanged(self):
        self._run("honestcap")

    def test_server_load_keeps_newest_proof(self):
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
        store["outbox_cancelled"] = [
            "old-cancel-%d" % i for i in range(500)
        ] + ["new-cancel"]
        store["undelivered_resolved"] = [
            "old-resolve-%d" % i for i in range(500)
        ] + ["new-resolve"]
        # Newest delivered proof first in a shuffled
        # store, ancient rows after it: input-order
        # last-500 evicts the newest proof.
        store["delivered"] = [{
            "client_id": "newest-send",
            "entry_id": entry["id"], "seq": 1,
            "ts": now}] + [{
            "client_id": "ancient-%d" % i,
            "entry_id": entry["id"], "seq": 1,
            "ts": now - 100000 - i}
            for i in range(500)]
        (root / "transcript.json").write_text(
            json.dumps(store))
        healed = adapter()
        self.assertEqual(
            healed._outbox_cancelled[-1], "new-cancel")
        self.assertEqual(
            len(healed._outbox_cancelled), 500)
        self.assertEqual(
            healed._undelivered_resolved[-1],
            "new-resolve")
        self.assertEqual(
            len(healed._undelivered_resolved), 500)
        self.assertIsNotNone(
            healed.delivered_reply("newest-send"))
        self.assertEqual(len(healed._delivered), 500)
        self.assertEqual(
            healed._delivered[-1]["client_id"],
            "newest-send")


if __name__ == "__main__":
    unittest.main()
