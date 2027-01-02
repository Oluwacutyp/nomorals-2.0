"""Devon web pending-store tails: far-future + identity.

The routes refuse a send/reminder more than a year ahead,
but the persisted loaders only bounded times to <2100: fifty
20-years-out rows loaded, filled both caps, and every new
schedule/reminder refused 409 behind rows that could never
fire inside the window. Identity was per-store only: a
scheduled id that was also a reminder id fired once and the
reminder deduped away silently, and a scheduled id under an
outbox-cancel tombstone fired anyway (the tombstone wins at
intake, consol42, but the fire tick never checked).

After: load drops rows beyond one max-ahead window (+skew),
rows whose id is tombstoned or names a retained entry, and
a reminder whose id a pending scheduled send already holds;
cleaned stores persist. Overdue and in-window rows keep.
"""
import json
import pathlib
import tempfile
import time
import unittest

from nomorals.social.chat.web import WebAdapter


class PendingTailTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = pathlib.Path(self.tmp.name)
        self.now = time.time()

    def _load(self, sched=(), rem=(), transcript=None):
        if transcript is not None:
            (self.dir / "transcript.json").write_text(
                json.dumps(transcript))
        (self.dir / "scheduled.json").write_text(json.dumps(
            {"version": 1, "scheduled": list(sched)}))
        (self.dir / "reminders.json").write_text(json.dumps(
            {"version": 1, "reminders": list(rem)}))
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token="x",
            transcript_dir=str(self.dir))
        adapter._handler = lambda message: None
        return adapter

    def _sched(self, sid, send_at, text="words"):
        return {"id": sid, "text": text,
                "send_at": send_at,
                "created_ts": self.now - 100}

    def _rem(self, rid, remind_at):
        return {"reminder_id": rid, "id": "t-1", "seq": 1,
                "remind_at": remind_at,
                "created_ts": self.now - 100}

    def _transcript(self, **over):
        base = {"version": 1, "seq": 1, "epoch": 0,
                "entries": [{"id": "t-1", "role": "you",
                             "text": "orig", "seq": 1,
                             "ts": self.now}]}
        base.update(over)
        return base

    def test_far_future_rows_do_not_fill_caps(self):
        far = self.now + 86400 * 365 * 20
        adapter = self._load(
            sched=[self._sched(f"sched-{i:016x}", far)
                   for i in range(50)],
            rem=[self._rem(f"remind-{i:016x}", far)
                 for i in range(50)],
            transcript=self._transcript())
        self.assertEqual(adapter.list_scheduled(), [])
        self.assertEqual(adapter._reminders, [])
        status, _ = adapter.schedule_message(
            "hi", self.now + 3600)
        self.assertEqual(status, 200)
        status, _ = adapter.add_reminder(
            "t-1", self.now + 3600)
        self.assertEqual(status, 200)
        stored = json.loads(
            (self.dir / "scheduled.json").read_text())
        self.assertNotIn(
            "far", json.dumps(stored))

    def test_shared_id_reminder_not_silently_lost(self):
        adapter = self._load(
            sched=[self._sched("shared-1",
                               self.now - 10,
                               "sched words")],
            rem=[self._rem("shared-1", self.now - 10)],
            transcript=self._transcript())
        # The colliding reminder is dropped at load, not
        # shown pending then deduped away at the tick.
        self.assertEqual(adapter._reminders, [])
        self.assertEqual(
            adapter.fire_due_scheduled(now=self.now), 1)
        texts = [e.get("text")
                 for e in adapter._transcript]
        self.assertIn("sched words", texts)

    def test_tombstoned_and_entry_ids_never_fire(self):
        adapter = self._load(
            sched=[self._sched("sched-cancelled",
                               self.now - 10,
                               "cancelled words"),
                   self._sched("t-1", self.now - 10,
                               "entry-id words"),
                   self._sched("sched-good",
                               self.now - 10,
                               "good words")],
            rem=[self._rem("remind-resolved",
                           self.now - 10)],
            transcript=self._transcript(
                outbox_cancelled=["sched-cancelled"],
                undelivered_resolved=["remind-resolved"]))
        self.assertEqual(
            [i["id"] for i in adapter.list_scheduled()],
            ["sched-good"])
        self.assertEqual(adapter._reminders, [])
        self.assertEqual(
            adapter.fire_due_scheduled(now=self.now), 1)
        texts = [e.get("text")
                 for e in adapter._transcript]
        self.assertIn("good words", texts)
        self.assertNotIn("cancelled words", texts)
        self.assertNotIn("entry-id words", texts)


if __name__ == "__main__":
    unittest.main()
