"""Devon web pending-send entry-namespace tails.

Consol55 refused entry-namespace ids at preview,
tombstone, delivered and intake, but the pending
stores themselves loaded them: a persisted
scheduled send named ``t-999`` fired and wrote a
delivered record squatting that entry identity,
a persisted reminder named ``t-888`` surfaced as
a transcript entry with that id at seq 4 (intake
then answered it duplicate), and a reminder
targeting a future ``t-777`` or a pending send id
loaded unhealed, ready to inherit the real entry
recorded later. Honest pending ids are
``sched-``/``remind-`` random and never canonical
``t-<seq>``; honest targets are retained or
aged-out entries.

After: entry-namespace scheduled/reminder ids
drop at load, reminder targets naming a future
entry or a send id drop at load, cleaned stores
persist, both UIs' scheduled/reminder cleaners
mirror the own-id law, honest rows stand.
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


class PendingEntryIdTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = pathlib.Path(self.tmp.name)
        self.now = time.time()

    def _adapter(self):
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token="x",
            transcript_dir=str(self.dir),
            media_dir=str(self.dir))
        adapter._handler = lambda message: None
        return adapter

    def _seed(self):
        adapter = self._adapter()
        adapter.record_transcript("you", "orig")
        adapter.record_transcript("devon", "reply")
        (self.dir / "scheduled.json").write_text(
            json.dumps({"version": 1, "scheduled": [
                {"id": "t-999", "text": "squat sched",
                 "send_at": self.now - 10,
                 "created_ts": self.now - 100},
                {"id": "sched-honest1",
                 "text": "honest sched",
                 "send_at": self.now + 3600,
                 "created_ts": self.now - 100}]}))
        (self.dir / "reminders.json").write_text(
            json.dumps({"version": 1, "reminders": [
                {"reminder_id": "t-888", "id": "t-1",
                 "seq": 1, "remind_at": self.now - 10,
                 "created_ts": self.now - 100},
                {"reminder_id": "remind-future1",
                 "id": "t-777", "seq": 777,
                 "remind_at": self.now - 10,
                 "created_ts": self.now - 100},
                {"reminder_id": "remind-send1",
                 "id": "sched-honest1", "seq": 0,
                 "remind_at": self.now + 3600,
                 "created_ts": self.now - 100},
                {"reminder_id": "remind-honest1",
                 "id": "t-1", "seq": 1,
                 "remind_at": self.now + 3600,
                 "created_ts": self.now - 100}]}))
        return self._adapter()

    def test_pending_own_ids_heal(self):
        healed = self._seed()
        self.assertEqual(
            [i["id"] for i in healed.list_scheduled()],
            ["sched-honest1"])
        self.assertEqual(
            healed.fire_due_scheduled(now=self.now), 0)
        self.assertEqual(
            healed.fire_due_reminders(now=self.now), 0)
        self.assertEqual(
            [e["id"] for e in healed._transcript],
            ["t-1", "t-2"])
        self.assertEqual(healed._delivered, [])
        self.assertNotIn(
            "t-999",
            (self.dir / "scheduled.json").read_text())
        self.assertNotIn(
            "t-888",
            (self.dir / "reminders.json").read_text())

    def test_reminder_target_identity_heals(self):
        healed = self._seed()
        self.assertEqual(
            [r["reminder_id"]
             for r in healed.list_reminders()],
            ["remind-honest1"])
        store = (
            self.dir / "reminders.json").read_text()
        self.assertNotIn("t-777", store)
        self.assertNotIn("remind-send1", store)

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
                extract(source, "scheduled"),
                extract(source, "remind")]))
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {scheduledCleanList," +
    "cleanReminderItem};")();
  const at = Date.now() / 1000 + 3600;
  return {
    schedEntry: f.scheduledCleanList([
      {id: "t-999", text: "ghost", send_at: at},
      {id: "sched-1", text: "hi", send_at: at}]),
    remEntry: f.cleanReminderItem(
      {reminder_id: "t-888", id: "t-1",
       remind_at: at, unavailable: true}),
    remHonest: f.cleanReminderItem(
      {reminder_id: "remind-1", id: "t-1",
       remind_at: at, unavailable: true})};
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for row in json.loads(proc.stdout):
            self.assertEqual(
                [i["id"] for i in row["schedEntry"]],
                ["sched-1"])
            self.assertIsNone(row["remEntry"])
            self.assertEqual(
                row["remHonest"]["reminder_id"],
                "remind-1")


if __name__ == "__main__":
    unittest.main()
