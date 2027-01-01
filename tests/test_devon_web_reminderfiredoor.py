"""Devon web reminder-fire door race (consol34).

Before: fire_due_reminders snapshotted the target
entry, then recorded and surfaced the reminder
outside the delivery lock every other door holds.
An edit or delete landing in that gap completed,
and the reminder then surfaced quoting the
edited-out / deleted words in its text and quote
snapshot, after the removal had already answered
success -- resurrecting removed words. A clear likewise completed
mid-fire (epoch checks kept it wordless, but the
ordering was accidental).
After: target snapshot + record + parts append are
serialised against clear/edit/delete and other
deliveries (the reaction lock, now every surfacing
door) -- they wait for the in-flight fire and then
win, and the mutate's quote rewrite then applies
to the surfaced reminder too. Landed != live.
"""
import tempfile
import threading
import time
import unittest

from nomorals.social.chat.web import WebAdapter


class ReminderFireDoorTests(unittest.TestCase):
    def _run(self, kind):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = WebAdapter(
                host="127.0.0.1", port=0, token="t",
                transcript_dir=tmp, media_dir=tmp)
            entry = adapter.record_transcript(
                "you", "secret words")
            now = time.time()
            status, _ = adapter.add_reminder(
                entry["id"], now + 3600)
            self.assertEqual(status, 200)
            entered = threading.Event()
            gate = threading.Event()
            original = adapter.record_transcript

            def paused(role, text, **kwargs):
                if role == "devon":
                    entered.set()
                    gate.wait(5)
                return original(role, text, **kwargs)

            adapter.record_transcript = paused
            fire = threading.Thread(
                target=lambda: adapter
                .fire_due_reminders(now=now + 3601))
            fire.start()
            self.assertTrue(entered.wait(5))
            done = threading.Event()

            def mutate():
                if kind == "edit":
                    adapter.edit_transcript_entry(
                        entry["id"], "new words")
                elif kind == "delete":
                    adapter.delete_transcript_entry(
                        entry["id"])
                else:
                    adapter.clear_transcript()
                done.set()

            mutator = threading.Thread(target=mutate)
            mutator.start()
            time.sleep(0.3)
            # The mutate waits out the in-flight fire.
            self.assertFalse(done.is_set())
            gate.set()
            fire.join(5)
            mutator.join(5)
            self.assertTrue(done.is_set())
            return adapter.transcript()["entries"]

    def test_edit_waits_then_wins(self):
        entries = self._run("edit")
        self.assertEqual(entries[0]["text"], "new words")
        reminder = entries[1]
        # The edit's quote rewrite reaches the surfaced
        # reminder; its text quoted the words as they
        # stood when it fired, before the edit landed.
        self.assertNotIn(
            "secret words",
            reminder.get("quote", {}).get("text", ""))

    def test_delete_waits_then_wins(self):
        entries = self._run("delete")
        self.assertTrue(entries[0].get("deleted"))
        reminder = entries[1]
        self.assertNotIn(
            "secret words",
            reminder.get("quote", {}).get("text", ""))

    def test_clear_waits_then_wins(self):
        self.assertEqual(self._run("clear"), [])


if __name__ == "__main__":
    unittest.main()
