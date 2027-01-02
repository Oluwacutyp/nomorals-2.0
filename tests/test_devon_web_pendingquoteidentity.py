"""Devon web pending-quote identity tails.

A pending quote (composer draft, scheduled send, failed
send) resolves by entry id, but that identity was outside
the law the other reference holders obey: the draft and
scheduled doors accepted a quote naming a future ``t-<seq>``
or a pending scheduled/reminder send id, stored it
unresolved, and when the real entry was recorded later
under that id the pending words inherited a quote nobody
chose; a failed send could carry the same squat as its
``quote_id``; and a persisted squat loaded and healed
never.

After: the pending-quote doors refuse future/send quote
identities in words (a retained or aged-out quote stands),
and a persisted squat quote drops at load while the
pending words themselves stand.
"""
import json
import pathlib
import tempfile
import time
import unittest

from nomorals.social.chat.web import WebAdapter


class PendingQuoteIdentityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = pathlib.Path(self.tmp.name)
        self.now = time.time()

    def _adapter(self):
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token="test-token",
            transcript_dir=str(self.dir),
            media_dir=str(self.dir))
        adapter._handler = lambda message: None
        return adapter

    def test_draft_and_scheduled_quote_squat_refused(self):
        adapter = self._adapter()
        entry = adapter.record_transcript("you", "orig")
        future = f"t-{adapter._transcript_seq + 1}"
        status, _ = adapter.schedule_message(
            "held", self.now + 3600, now=self.now)
        self.assertEqual(status, 200)
        sched_id = adapter.list_scheduled()[0]["id"]
        reminder = adapter.add_reminder(
            entry["id"], self.now + 3600, now=self.now)
        reminder_id = reminder[1]["reminder"]["reminder_id"]
        for squat in (future, sched_id, reminder_id):
            status, payload = adapter.set_draft(
                {"text": "draft", "attach": 0,
                 "quote": {"id": squat,
                           "unresolved": True}}, 0)
            self.assertEqual(status, 400, payload)
            status, payload = adapter.schedule_message(
                "later", self.now + 3600,
                quote={"id": squat, "unresolved": True},
                now=self.now)
            self.assertEqual(status, 400, payload)
        # Nothing squatted was stored.
        self.assertIsNone(
            adapter._composer_draft["draft"])
        self.assertEqual(len(adapter.list_scheduled()), 1)
        self.assertNotIn(
            "quote", adapter.list_scheduled()[0])
        # Retained and aged-out quotes still stand.
        status, payload = adapter.set_draft(
            {"text": "draft", "attach": 0,
             "quote": {"id": entry["id"],
                       "unresolved": True}}, 0)
        self.assertEqual(status, 200, payload)
        self.assertEqual(
            payload["composer_draft"]["draft"]
            ["quote"]["text"], "orig")
        rev = payload["composer_draft"]["rev"]
        status, payload = adapter.set_draft(
            {"text": "draft", "attach": 0,
             "quote": {"id": "aged-1",
                       "unresolved": True}}, rev)
        self.assertEqual(status, 200, payload)
        self.assertEqual(
            payload["composer_draft"]["draft"]["quote"],
            {"id": "aged-1", "unresolved": True})
        # The later real entry inherits no pending quote.
        later = adapter.record_transcript(
            "devon", "words never chosen")
        self.assertEqual(later["id"], future)
        self.assertEqual(
            adapter._draft_snapshot_locked()["draft"]
            ["quote"],
            {"id": "aged-1", "unresolved": True})

    def test_undelivered_quote_squat_refused(self):
        adapter = self._adapter()
        entry = adapter.record_transcript("you", "orig")
        future = f"t-{adapter._transcript_seq + 1}"
        adapter.schedule_message(
            "held", self.now + 3600, now=self.now)
        sched_id = adapter.list_scheduled()[0]["id"]
        for index, squat in enumerate(
                (future, sched_id, "failed-self")):
            client_id = (
                "failed-self" if squat == "failed-self"
                else f"failed-{index}")
            status, payload = adapter.set_undelivered(
                "register", client_id,
                {"client_id": client_id,
                 "text": "failed words",
                 "quote_id": squat})
            self.assertEqual(status, 400, payload)
        self.assertEqual(adapter._undelivered_items, [])
        # Retained and aged-out quote ids still stand.
        for client_id, quote_id in (
                ("failed-ok", entry["id"]),
                ("failed-aged", "aged-1")):
            status, payload = adapter.set_undelivered(
                "register", client_id,
                {"client_id": client_id,
                 "text": "failed words",
                 "quote_id": quote_id})
            self.assertEqual(status, 200, payload)
        self.assertEqual(
            sorted(i["quote_id"]
                   for i in adapter._undelivered_items),
            sorted([entry["id"], "aged-1"]))

    def test_persisted_quote_squat_heals_at_load(self):
        adapter = self._adapter()
        entry = adapter.record_transcript("you", "orig")
        future = f"t-{adapter._transcript_seq + 1}"
        # Plant a pre-law / corrupt store by hand: squat
        # quotes in the draft, a scheduled send and a
        # failed send, beside honest aged-out quotes.
        transcript_path = self.dir / "transcript.json"
        store = json.loads(transcript_path.read_text())
        store["composer_draft"] = {
            "rev": 3,
            "draft": {"text": "draft words", "attach": 0,
                      "quote": {"id": future,
                                "unresolved": True}}}
        store["undelivered_items"] = [
            {"client_id": "failed-1",
             "text": "failed words", "quote_id": future},
            {"client_id": "failed-2",
             "text": "failed two", "quote_id": "aged-1"}]
        transcript_path.write_text(json.dumps(store))
        scheduled_path = self.dir / "scheduled.json"
        scheduled_path.write_text(json.dumps({
            "version": 1,
            "scheduled": [
                {"id": "sched-planted1",
                 "text": "sched words",
                 "send_at": self.now + 3600,
                 "created_ts": self.now,
                 "quote": {"id": future,
                           "unresolved": True}},
                {"id": "sched-planted2",
                 "text": "sched two",
                 "send_at": self.now + 3700,
                 "created_ts": self.now,
                 "quote": {"id": "aged-1",
                           "unresolved": True}}]}))
        healed = self._adapter()
        draft = healed._draft_snapshot_locked()["draft"]
        self.assertEqual(draft["text"], "draft words")
        self.assertNotIn("quote", draft)
        items = healed.list_scheduled()
        self.assertEqual(
            [i["text"] for i in items],
            ["sched words", "sched two"])
        self.assertNotIn("quote", items[0])
        self.assertEqual(
            items[1]["quote"],
            {"id": "aged-1", "unresolved": True})
        self.assertNotIn(
            "quote_id", healed._undelivered_items[0])
        self.assertEqual(
            healed._undelivered_items[1]["quote_id"],
            "aged-1")
        # The cleaned stores persist: no squat reloads.
        self.assertNotIn(
            future, transcript_path.read_text())
        self.assertNotIn(
            future, scheduled_path.read_text())
        # The later real entry inherits nothing.
        later = healed.record_transcript(
            "devon", "words never chosen")
        self.assertEqual(later["id"], future)
        self.assertNotIn(
            "quote",
            healed._draft_snapshot_locked()["draft"])


if __name__ == "__main__":
    unittest.main()
