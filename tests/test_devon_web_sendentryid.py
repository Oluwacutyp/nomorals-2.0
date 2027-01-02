"""Devon web send-id entry-namespace tails.

Marks, quotes and places refuse a future ``t-<seq>``
or a send id, but the send namespace itself never
refused the entry namespace: a queued/failed preview
could register under a retained entry id (``t-1``,
shown queued beside the delivered original) or a
future one (``t-999``, squatting the real entry
recorded later under that id and filling the bounded
preview caps), cancel/resolve then tombstoned the
entry id, intake claimed it as a send, and persisted
preview/tombstone/delivered rows naming it loaded
unhealed. Honest client ids are random and never
canonical ``t-<seq>``.

After: entry-namespace ids refuse at preview
register/cancel/resolve and intake claim, persisted
squat rows drop at load and the cleaned store
persists, both UIs' preview/tombstone cleaners
mirror the law, and honest random send ids stand.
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


class SendEntryIdTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = pathlib.Path(self.tmp.name)
        self.now = time.time()

    def _adapter(self):
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token="t",
            transcript_dir=str(self.dir),
            media_dir=str(self.dir))
        adapter._handler = lambda message: None
        return adapter

    def test_doors_refuse_entry_namespace(self):
        adapter = self._adapter()
        adapter.record_transcript("you", "orig")
        adapter.record_transcript("devon", "reply")
        for cid in ("t-1", "t-999"):
            self.assertEqual(adapter.set_outbox(
                "register", cid,
                {"client_id": cid,
                 "preview": "ghost queued",
                 "queued_ts": self.now * 1000})[0],
                409, cid)
            self.assertEqual(adapter.set_outbox(
                "cancel", cid)[0], 409, cid)
            self.assertEqual(adapter.set_undelivered(
                "register", cid,
                {"client_id": cid,
                 "text": "ghost failed",
                 "ts": self.now})[0], 409, cid)
            self.assertEqual(adapter.set_undelivered(
                "resolve", cid)[0], 409, cid)
            self.assertEqual(
                adapter.claim_send(cid)[0],
                "reserved", cid)
        self.assertEqual(adapter._outbox_items, [])
        self.assertEqual(adapter._undelivered_items, [])
        self.assertEqual(adapter._outbox_cancelled, [])
        self.assertEqual(
            adapter._undelivered_resolved, [])
        # Honest random send ids stand everywhere.
        self.assertEqual(adapter.set_outbox(
            "register", "queued-1",
            {"client_id": "queued-1",
             "preview": "hi",
             "queued_ts": self.now * 1000})[0], 200)
        self.assertEqual(
            adapter.claim_send("send-1")[0], "claimed")
        adapter.release_send_claim("send-1")

    def test_persisted_squat_rows_heal(self):
        adapter = self._adapter()
        adapter.record_transcript("you", "orig")
        path = self.dir / "transcript.json"
        store = json.loads(path.read_text())
        store["outbox_items"] = [
            {"client_id": "t-1",
             "preview": "dup of orig",
             "queued_ts": self.now * 1000},
            {"client_id": "queued-1",
             "preview": "honest queued",
             "queued_ts": self.now * 1000}]
        store["undelivered_items"] = [
            {"client_id": "t-999",
             "text": "future failed",
             "ts": self.now}]
        store["outbox_cancelled"] = ["t-1", "gone-1"]
        store["undelivered_resolved"] = ["t-999"]
        store["delivered"] = [
            {"client_id": "t-888",
             "entry_id": "t-1", "seq": 1,
             "ts": self.now},
            {"client_id": "send-1",
             "entry_id": "t-1", "seq": 1,
             "ts": self.now}]
        path.write_text(json.dumps(store))
        healed = self._adapter()
        self.assertEqual(
            [i["client_id"]
             for i in healed._outbox_items],
            ["queued-1"])
        self.assertEqual(healed._undelivered_items, [])
        self.assertEqual(
            healed._outbox_cancelled, ["gone-1"])
        self.assertEqual(
            healed._undelivered_resolved, [])
        self.assertEqual(
            [r["client_id"] for r in healed._delivered],
            ["send-1"])
        self.assertNotIn("t-999", path.read_text())
        self.assertNotIn("t-888", path.read_text())

    @unittest.skipUnless(shutil.which("node"),
                         "node required")
    def test_js_cleaners_mirror_entry_law(self):
        def extract(source, name):
            match = re.search(
                r"/\* " + name + r":start.*?"
                r"/\* " + name + r":end \*/",
                source, re.S)
            self.assertIsNotNone(match, name)
            return match.group(0)
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join([
                extract(source, "outboxsync"),
                extract(source, "undelivered-panel")]))
        script = """
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {cleanSyncedOutboxItem," +
    "cleanOutboxCancelled," +
    "cleanSyncedUndeliveredItem," +
    "cleanUndeliveredResolved};")();
  return {
    outEntry: f.cleanSyncedOutboxItem(
      {client_id: "t-1", preview: "ghost"}),
    outFuture: f.cleanSyncedOutboxItem(
      {client_id: "t-999", preview: "ghost"}),
    outHonest: f.cleanSyncedOutboxItem(
      {client_id: "queued-1", preview: "hi"}),
    cancelled: f.cleanOutboxCancelled(
      ["t-1", "gone-1"]),
    undEntry: f.cleanSyncedUndeliveredItem(
      {client_id: "t-999", text: "ghost"}),
    undHonest: f.cleanSyncedUndeliveredItem(
      {client_id: "failed-1", text: "hi"}),
    resolved: f.cleanUndeliveredResolved(
      ["t-999", "gone-2"])};
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for row in json.loads(proc.stdout):
            self.assertIsNone(row["outEntry"])
            self.assertIsNone(row["outFuture"])
            self.assertEqual(
                row["outHonest"]["client_id"],
                "queued-1")
            self.assertEqual(row["cancelled"], ["gone-1"])
            self.assertIsNone(row["undEntry"])
            self.assertEqual(
                row["undHonest"]["client_id"],
                "failed-1")
            self.assertEqual(row["resolved"], ["gone-2"])


if __name__ == "__main__":
    unittest.main()
