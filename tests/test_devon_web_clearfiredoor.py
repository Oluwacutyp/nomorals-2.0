"""Devon web clear-vs-pending-fire race (consol31).

Before: clear-everywhere wiped the transcript, reply
parts and pending reminders, but a reminder or
scheduled send already claimed by its fire loop
overtook it: the reminder surfaced after the clear
with the cleared words in a fresh transcript entry
and the parts log, and a scheduled send recorded
and delivered with the cleared quote snapshot. The
main send door already re-checks the epoch at
record time; the pending-fire doors did not.
After: both fire loops capture the epoch at claim
and record under it -- a clear landing mid-fire
wins (reminder never surfaces, scheduled stays
pending and fires clean on the next tick with its
quote unresolved), and a clear between record and
the parts append drops the part. Landed != live.
"""
import tempfile
import time
import unittest

from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import WebAdapter


class ClearFireDoorTests(unittest.TestCase):
    def _adapter(self, tmp):
        return WebAdapter(
            host="127.0.0.1", port=0, token="x",
            transcript_dir=tmp, media_dir=tmp)

    def _texts(self, adapter):
        return [e.get("text") for e in
                adapter.transcript()["entries"]]

    def test_reminder_clear_mid_fire_never_surfaces(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._adapter(tmp)
            entry = adapter.record_transcript(
                "you", "secret words to clear")
            now = time.time()
            status, _res = adapter.add_reminder(
                entry["id"], now + 3600)
            self.assertEqual(status, 200)
            orig = web_mod._quote_snapshot

            def quote_then_clear(target):
                snap = orig(target)
                adapter.clear_transcript()
                return snap

            web_mod._quote_snapshot = quote_then_clear
            try:
                fired = adapter.fire_due_reminders(
                    now=now + 3601)
            finally:
                web_mod._quote_snapshot = orig
            self.assertEqual(fired, 0)
            self.assertEqual(self._texts(adapter), [])
            parts, _dropped = adapter.drain_parts(
                adapter.chat.key, "")
            self.assertEqual(parts, [])
            self.assertEqual(adapter.list_reminders(), [])
            self.assertEqual(
                adapter.fire_due_reminders(
                    now=now + 3602), 0)
            self.assertEqual(self._texts(adapter), [])

    def test_scheduled_clear_mid_fire_refires_clean(self):
        with tempfile.TemporaryDirectory() as tmp:
            seen = []
            adapter = self._adapter(tmp)
            adapter._handler = seen.append
            parent = adapter.record_transcript(
                "devon", "quoted secret")
            now = time.time()
            status, _res = adapter.schedule_message(
                "scheduled words", now + 3600,
                quote={"id": parent["id"],
                       "role": "devon",
                       "text": "quoted secret"})
            self.assertEqual(status, 200)
            orig = adapter.record_transcript
            cleared = []

            def record_after_clear(*args, **kwargs):
                if not cleared:
                    cleared.append(True)
                    adapter.clear_transcript()
                return orig(*args, **kwargs)

            adapter.record_transcript = record_after_clear
            fired = adapter.fire_due_scheduled(
                now=now + 3601)
            adapter.record_transcript = orig
            # Clear wins this tick: nothing recorded,
            # nothing delivered, item stays pending.
            self.assertEqual(fired, 0)
            self.assertEqual(seen, [])
            self.assertEqual(self._texts(adapter), [])
            self.assertEqual(
                len(adapter.list_scheduled()), 1)
            # Next tick fires clean: scheduled words
            # deliver, cleared quote unresolved.
            fired = adapter.fire_due_scheduled(
                now=now + 3602)
            self.assertEqual(fired, 1)
            self.assertEqual(len(seen), 1)
            self.assertEqual(seen[0].text,
                             "scheduled words")
            self.assertNotIn(
                "quoted_text", seen[0].meta)
            entries = adapter.transcript()["entries"]
            self.assertEqual(
                [e.get("text") for e in entries],
                ["scheduled words"])
            self.assertEqual(
                entries[0].get("quote"),
                {"id": parent["id"],
                 "unresolved": True})

    def test_reminder_clear_before_parts_drops_part(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._adapter(tmp)
            entry = adapter.record_transcript(
                "you", "secret words to clear")
            now = time.time()
            status, _res = adapter.add_reminder(
                entry["id"], now + 3600)
            self.assertEqual(status, 200)
            orig = adapter.remember_delivered

            def remember_after_clear(*args, **kwargs):
                adapter.clear_transcript()
                return orig(*args, **kwargs)

            adapter.remember_delivered = \
                remember_after_clear
            fired = adapter.fire_due_reminders(
                now=now + 3601)
            adapter.remember_delivered = orig
            self.assertEqual(fired, 0)
            self.assertEqual(self._texts(adapter), [])
            parts, _dropped = adapter.drain_parts(
                adapter.chat.key, "")
            self.assertEqual(parts, [])
            reply = adapter.delivered_reply(
                adapter.transcript()["entries"] and ""
                or _reminder_id(adapter))
            if reply is not None:
                self.assertNotIn(
                    "secret",
                    str(reply.get("quote") or ""))


def _reminder_id(adapter):
    # The dedupe identity survives the clear; find
    # it without depending on the wiped reminder.
    for rec in adapter._delivered:
        return rec["client_id"]
    return ""


if __name__ == "__main__":
    unittest.main()
