"""Devon web remaining future-ts tails.

Mark/place/outbox/draft times heal past the
clock-skew allowance, but the last server-stamped
times did not: a persisted far-future entry ts
(the 2100 bound) was served verbatim forever
(2099 date divider, future activity bucket,
export/stats range topped), scheduled/reminder
created_ts loaded and re-served future and stayed
in their stores, the saved/reminder snapshots
re-emitted a future saved/created time, and both
UIs' saved/place/undelivered cleaners kept a
future time the server law reads as unknown (a
future place from another device also blocked
this device recording a plain place while
reading as nowhere in Elsewhere).

After: entry/update, scheduled/reminder created
and snapshot times past the skew allowance read
as unknown at load, the cleaned stores persist,
both UIs mirror the law, and honest recent and
skew times stand. Scheduled/reminder due times
are legitimately future and untouched.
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
FUTURE = 4102444799


class EntryFutureTsTests(unittest.TestCase):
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

    def test_entry_and_created_future_heal(self):
        adapter = self._adapter()
        first = adapter.record_transcript("you", "orig")
        second = adapter.record_transcript(
            "devon", "reply")
        self.assertEqual(
            adapter.schedule_message(
                "later", self.now + 3600)[0], 200)
        self.assertEqual(
            adapter.add_reminder(
                first["id"], self.now + 3600)[0], 200)
        path = self.dir / "transcript.json"
        store = json.loads(path.read_text())
        for entry in store["entries"]:
            if entry["id"] == first["id"]:
                entry["ts"] = FUTURE
        store["saved"] = [{
            "id": second["id"], "seq": 2,
            "saved_ts": FUTURE}]
        path.write_text(json.dumps(store))
        for name, key in (
                ("scheduled.json", "scheduled"),
                ("reminders.json", "reminders")):
            store_path = self.dir / name
            data = json.loads(store_path.read_text())
            data[key][0]["created_ts"] = FUTURE
            store_path.write_text(json.dumps(data))
        healed = self._adapter()
        sync = healed.transcript()
        by_id = {e["id"]: e for e in sync["entries"]}
        self.assertEqual(by_id[first["id"]]["ts"], 0.0)
        self.assertLess(
            by_id[second["id"]]["ts"], self.now + 300)
        self.assertNotIn(
            "saved_ts", sync["saved"][0])
        self.assertEqual(
            healed.list_scheduled()[0]["created_ts"],
            0.0)
        self.assertGreater(
            healed.list_scheduled()[0]["send_at"],
            self.now)
        self.assertNotIn(
            "created_ts", healed.list_reminders()[0])
        self.assertGreater(
            healed.list_reminders()[0]["remind_at"],
            self.now)
        for name in ("transcript.json",
                     "scheduled.json",
                     "reminders.json"):
            self.assertNotIn(
                str(FUTURE),
                (self.dir / name).read_text(), name)

    def test_honest_and_skew_times_stand(self):
        adapter = self._adapter()
        first = adapter.record_transcript("you", "orig")
        skew = self.now + 60
        path = self.dir / "transcript.json"
        store = json.loads(path.read_text())
        store["entries"][0]["ts"] = skew
        path.write_text(json.dumps(store))
        healed = self._adapter()
        self.assertEqual(
            healed.transcript()["entries"][0]["ts"],
            skew)
        self.assertEqual(first["id"], "t-1")

    @unittest.skipUnless(shutil.which("node"),
                         "node required")
    def test_js_cleaners_mirror_past_law(self):
        def extract(source, name):
            match = re.search(
                r"/\* " + name + r":start.*?"
                r"/\* " + name + r":end \*/",
                source, re.S)
            self.assertIsNotNone(match, name)
            return match.group(0)
        # placevisibility needs recents helpers;
        # saved/undelivered blocks are self-contained
        # apart from place device label helpers.
        pairs = []
        for source in (JS, CONSOLE):
            pairs.append("\n".join([
                "function recentEntry(hash) {" +
                " return {hash: hash, label: 'Chat'}; }",
                extract(source, "placevisibility"),
                extract(source, "saved"),
                extract(source, "undelivered-panel")]))
        script = """
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const now = Number(process.argv[1]);
const FUT = 4102444799;
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {cleanSavedItem, cleanCurrentPlace," +
    "placeShouldRecord, elsewherePlace," +
    "cleanSyncedUndeliveredItem};")();
  return {
    savedFuture: f.cleanSavedItem({id: "t-1",
      role: "you", text: "hi", seq: 1,
      saved_ts: FUT}),
    savedRecent: f.cleanSavedItem({id: "t-1",
      role: "you", text: "hi", seq: 1,
      saved_ts: now - 10}),
    placeFuture: f.cleanCurrentPlace({
      hash: "#/chat", device: "dev-12345678",
      ts: FUT}),
    placeRecent: f.cleanCurrentPlace({
      hash: "#/chat", device: "dev-12345678",
      ts: now - 10}),
    shouldRecord: f.placeShouldRecord({
      hash: "#/chat", device: "dev-12345678",
      ts: FUT}, "own-12345678", "#/chat"),
    undelFuture: f.cleanSyncedUndeliveredItem({
      client_id: "c1", text: "hi", ts: FUT}),
    undelRecent: f.cleanSyncedUndeliveredItem({
      client_id: "c1", text: "hi", ts: now - 10}),
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script, str(self.now)],
            input=json.dumps(pairs),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        self.assertNotIn("saved_ts", r["savedFuture"])
        self.assertEqual(
            r["savedRecent"]["saved_ts"], self.now - 10)
        self.assertIsNone(r["placeFuture"])
        self.assertEqual(
            r["placeRecent"]["ts"], self.now - 10)
        self.assertTrue(r["shouldRecord"])
        self.assertEqual(r["undelFuture"]["ts"], 0)
        self.assertEqual(
            r["undelRecent"]["ts"], self.now - 10)


if __name__ == "__main__":
    unittest.main()
