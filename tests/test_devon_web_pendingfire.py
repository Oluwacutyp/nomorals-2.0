"""Devon web pending-fire race honesty (audit14).

Before: fire_due_scheduled / fire_due_reminders snapshotted
every due item and marked the whole batch firing up front,
then worked through it (scheduled delivery runs the runtime
handler, which can take a while). Cancelling a due item that
had not started yet answered 200 "will not be sent" — and
then it sent anyway. Rescheduling / snoozing it answered
200 with the new time — and then it fired at the old time.
Cancelling the item actually firing also answered 200
while it delivered/surfaced regardless. Reschedule and
snooze already refused a firing item in words; cancel did
not, and neither guard covered the not-yet-started batch
members.

After: each due item is claimed one at a time, re-read from
the current store at claim time. A cancel / reschedule /
snooze that lands before the claim wins (the item is gone
or no longer due, so the batch skips it); one that lands
after the claim refuses 409 *_firing in words, nothing
changed. What the UI is told is what happens.
"""
import tempfile
import time
import unittest

from nomorals.social.chat.web import WebAdapter

SECRET = "pendingfire-secret"


def _adapter(tmp):
    return WebAdapter(host="127.0.0.1", port=0,
                      token=SECRET, media_dir=tmp)


class ScheduledFireRaceTests(unittest.TestCase):
    def _two_due(self, adapter, now):
        ids = []
        for text in ("first due", "second due"):
            status, result = adapter.schedule_message(
                text, now + 60, now=now)
            self.assertEqual(status, 200, result)
            ids.append(result["scheduled_item"]["id"])
        return ids

    def test_cancel_not_yet_started_due_item_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = time.time()
            adapter = _adapter(tmp)
            first_id, second_id = self._two_due(adapter, now)
            seen = []
            answers = {}

            def handler(message):
                seen.append(message.text)
                if message.text == "first due":
                    # The user cancels the second message
                    # while the first is being delivered.
                    answers["cancel_second"] = \
                        adapter.cancel_scheduled(second_id)
                    # And tries to cancel the one firing.
                    answers["cancel_first"] = \
                        adapter.cancel_scheduled(first_id)

            adapter._handler = handler
            fired = adapter.fire_due_scheduled(now + 120)
            self.assertEqual(fired, 1)
            self.assertEqual(seen, ["first due"])
            status, _ = answers["cancel_second"]
            self.assertEqual(status, 200)
            status, result = answers["cancel_first"]
            self.assertEqual(status, 409, result)
            self.assertEqual(result["code"],
                             "scheduled_firing")
            self.assertIn("sending right now",
                          result["error"])
            self.assertEqual(adapter.list_scheduled(), [])
            texts = [e["text"] for e in
                     adapter.transcript()["entries"]]
            self.assertNotIn("second due", texts)

    def test_reschedule_not_yet_started_due_item_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = time.time()
            adapter = _adapter(tmp)
            _first_id, second_id = self._two_due(adapter, now)
            seen = []
            answers = {}

            def handler(message):
                seen.append(message.text)
                if message.text == "first due":
                    answers["reschedule"] = \
                        adapter.reschedule_scheduled(
                            second_id, now + 3600,
                            now=now + 120)

            adapter._handler = handler
            fired = adapter.fire_due_scheduled(now + 120)
            self.assertEqual(fired, 1)
            self.assertEqual(seen, ["first due"])
            status, _ = answers["reschedule"]
            self.assertEqual(status, 200)
            pending = adapter.list_scheduled()
            self.assertEqual([i["id"] for i in pending],
                             [second_id])
            self.assertAlmostEqual(pending[0]["send_at"],
                                   now + 3600, delta=1)
            # It still fires, once, at the new time.
            self.assertEqual(
                adapter.fire_due_scheduled(now + 3601), 1)
            self.assertEqual(seen,
                             ["first due", "second due"])


class ReminderFireRaceTests(unittest.TestCase):
    def _two_due(self, adapter, now):
        rids = []
        for text in ("first note", "second note"):
            entry = adapter.record_transcript("you", text)
            status, result = adapter.add_reminder(
                entry["id"], now + 3600, now=now)
            self.assertEqual(status, 200, result)
            rids.append(result["reminder"]["reminder_id"])
        return rids

    def _hook_first_surface(self, adapter, action):
        """Run action() as the first reminder surfaces."""
        original = adapter.record_transcript
        done = []

        def hooked(role, text, **kwargs):
            entry = original(role, text, **kwargs)
            if role == "devon" and not done:
                done.append(True)
                action()
            return entry

        adapter.record_transcript = hooked

    def test_cancel_not_yet_started_due_reminder_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = time.time()
            adapter = _adapter(tmp)
            first_rid, second_rid = self._two_due(
                adapter, now)
            answers = {}

            def action():
                answers["cancel_second"] = \
                    adapter.cancel_reminder(second_rid)
                answers["cancel_first"] = \
                    adapter.cancel_reminder(first_rid)

            self._hook_first_surface(adapter, action)
            fired = adapter.fire_due_reminders(
                now=now + 3605)
            self.assertEqual(fired, 1)
            status, _ = answers["cancel_second"]
            self.assertEqual(status, 200)
            status, result = answers["cancel_first"]
            self.assertEqual(status, 409, result)
            self.assertEqual(result["code"],
                             "reminder_firing")
            self.assertIn("firing right now",
                          result["error"])
            self.assertEqual(
                adapter.transcript()["reminders"], [])
            surfaced = [e for e in
                        adapter.transcript()["entries"]
                        if e["id"] in (first_rid, second_rid)]
            self.assertEqual([e["id"] for e in surfaced],
                             [first_rid])

    def test_snooze_not_yet_started_due_reminder_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = time.time()
            adapter = _adapter(tmp)
            _first_rid, second_rid = self._two_due(
                adapter, now)
            answers = {}

            def action():
                answers["snooze"] = adapter.snooze_reminder(
                    second_rid, now + 7200, now=now + 3605)

            self._hook_first_surface(adapter, action)
            fired = adapter.fire_due_reminders(
                now=now + 3605)
            self.assertEqual(fired, 1)
            status, _ = answers["snooze"]
            self.assertEqual(status, 200)
            pending = adapter.transcript()["reminders"]
            self.assertEqual(
                [r["reminder_id"] for r in pending],
                [second_rid])
            self.assertAlmostEqual(pending[0]["remind_at"],
                                   now + 7200, delta=1)
            # It still surfaces, once, at the new time.
            self.assertEqual(
                adapter.fire_due_reminders(now=now + 7205),
                1)
            self.assertEqual(
                adapter.transcript()["reminders"], [])


if __name__ == "__main__":
    unittest.main()
