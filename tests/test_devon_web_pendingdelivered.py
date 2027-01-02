"""Devon web pending-send delivered-identity tails.

A pending scheduled send / reminder id doubles as
its exactly-once delivered client_id, and the fire
tick answers a delivered record by silently removing
the pending row instead of firing it. But the load
doors never refused that identity: a persisted
future scheduled send / reminder naming an already
delivered client_id loaded and rode every sync as
pending (filling the bounded caps and refusing new
schedules/reminders), then vanished at its due time
without ever firing. The delivered record is the
proof it already fired (the crash-after-delivery
case the fire tick dedupes), so the pending row is
dead at load, exactly like a tombstoned id.

After: delivered-naming scheduled/reminder rows
drop at load, cleaned stores persist, honest
pending rows stand and fire.
"""
import json
import pathlib
import tempfile
import time
import unittest

from nomorals.social.chat.web import WebAdapter


class PendingDeliveredTests(unittest.TestCase):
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
        entry = adapter.record_transcript("you", "orig")
        adapter.remember_delivered(
            "sched-done1", entry, [], None)
        adapter.remember_delivered(
            "remind-done1", entry, [], None)
        (self.dir / "scheduled.json").write_text(
            json.dumps({"version": 1, "scheduled": [
                {"id": "sched-done1",
                 "text": "already delivered words",
                 "send_at": self.now + 3600,
                 "created_ts": self.now - 100},
                {"id": "sched-honest1",
                 "text": "honest sched",
                 "send_at": self.now + 3600,
                 "created_ts": self.now - 100}]}))
        (self.dir / "reminders.json").write_text(
            json.dumps({"version": 1, "reminders": [
                {"reminder_id": "remind-done1",
                 "id": "t-1", "seq": 1,
                 "remind_at": self.now + 3600,
                 "created_ts": self.now - 100},
                {"reminder_id": "remind-honest1",
                 "id": "t-1", "seq": 1,
                 "remind_at": self.now + 3600,
                 "created_ts": self.now - 100}]}))
        return self._adapter()

    def test_delivered_scheduled_heals(self):
        healed = self._seed()
        self.assertEqual(
            [i["id"] for i in healed.list_scheduled()],
            ["sched-honest1"])
        self.assertNotIn(
            "sched-done1",
            (self.dir / "scheduled.json").read_text())

    def test_delivered_reminder_heals(self):
        healed = self._seed()
        self.assertEqual(
            [r["reminder_id"]
             for r in healed.list_reminders()],
            ["remind-honest1"])
        self.assertNotIn(
            "remind-done1",
            (self.dir / "reminders.json").read_text())

    def test_honest_pending_stand_and_fire(self):
        healed = self._seed()
        self.assertEqual(
            healed.fire_due_scheduled(
                now=self.now + 7200), 1)
        self.assertEqual(
            healed.fire_due_reminders(
                now=self.now + 7200), 1)
        texts = [e["text"] for e in healed._transcript]
        self.assertIn("honest sched", texts)
        self.assertNotIn(
            "already delivered words", texts)


if __name__ == "__main__":
    unittest.main()
