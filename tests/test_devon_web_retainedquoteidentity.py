"""Devon web retained-quote / delivered-tombstone identity tails.

Pending quotes obey the quote identity law, but a retained
entry's quote did not: importing a reply quoting a future
``t-<seq>`` or a pending reminder id stored it unresolved,
and when the real entry was recorded later under that id
the reply inherited a quote nobody chose on reload; a
persisted entry/delivered quote naming a future id served
forged words, then inherited the real entry. Separately, a
persisted cancel/resolve tombstone naming an
already-delivered send loaded beside the delivered record,
so an exactly-once retry answered ``cancelled`` instead of
the duplicate proof.

After: squat retained/delivered quotes drop (the entry and
honest retained/aged-out quotes stand), and delivered
identity wins over a tombstone at load.
"""
import json
import pathlib
import tempfile
import time
import unittest

from nomorals.social.chat.web import WebAdapter


class RetainedQuoteIdentityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = pathlib.Path(self.tmp.name)
        self.now = time.time()

    def _adapter(self):
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token="<redacted>",
            transcript_dir=str(self.dir),
            media_dir=str(self.dir))
        adapter._handler = lambda message: None
        return adapter

    def test_import_quote_squat_drops(self):
        adapter = self._adapter()
        entry = adapter.record_transcript("you", "orig")
        future = f"t-{adapter._transcript_seq + 2}"
        reminder = adapter.add_reminder(
            entry["id"], self.now + 3600, now=self.now)
        reminder_id = reminder[1]["reminder"]["reminder_id"]
        result = adapter.import_transcript([
            {"id": "imp-future", "role": "you",
             "text": "reply future",
             "quote": {"id": future, "unresolved": True}},
            {"id": "imp-reminder", "role": "you",
             "text": "reply reminder",
             "quote": {"id": reminder_id,
                       "unresolved": True}},
            {"id": "imp-aged", "role": "you",
             "text": "reply aged",
             "quote": {"id": "aged-1",
                       "unresolved": True}},
            {"id": "imp-retained", "role": "you",
             "text": "reply retained",
             "quote": {"id": entry["id"],
                       "unresolved": True}},
        ])
        self.assertEqual(result["imported"], 4)
        by_id = {e["id"]: e for e in adapter._transcript}
        self.assertNotIn("quote", by_id["imp-future"])
        self.assertNotIn("quote", by_id["imp-reminder"])
        self.assertEqual(
            by_id["imp-aged"]["quote"],
            {"id": "aged-1", "unresolved": True})
        self.assertEqual(
            by_id["imp-retained"]["quote"]["text"], "orig")
        # The later real entries inherit no quote, on
        # reload either.
        adapter.record_transcript(
            "devon", "words never chosen")
        self.assertEqual(
            adapter.fire_due_reminders(
                now=self.now + 7200), 1)
        healed = self._adapter()
        by_id = {e["id"]: e for e in healed._transcript}
        self.assertNotIn("quote", by_id["imp-future"])
        self.assertNotIn("quote", by_id["imp-reminder"])
        self.assertEqual(
            by_id["imp-aged"]["quote"],
            {"id": "aged-1", "unresolved": True})

    def test_persisted_quote_squat_heals_at_load(self):
        adapter = self._adapter()
        entry = adapter.record_transcript("you", "orig")
        adapter.remember_delivered(
            "send-done1", entry, [],
            {"id": "t-999", "unresolved": True})
        transcript_path = self.dir / "transcript.json"
        store = json.loads(transcript_path.read_text())
        store["entries"].append({
            "id": "planted-1",
            "seq": store["seq"] + 1,
            "role": "you", "text": "planted",
            "ts": self.now,
            "quote": {"id": "t-99",
                      "role": "devon",
                      "text": "FORGED WORDS"}})
        store["entries"].append({
            "id": "planted-2",
            "seq": store["seq"] + 2,
            "role": "you", "text": "planted aged",
            "ts": self.now,
            "quote": {"id": "aged-1",
                      "unresolved": True}})
        store["seq"] += 2
        transcript_path.write_text(json.dumps(store))
        healed = self._adapter()
        by_id = {e["id"]: e for e in healed._transcript}
        self.assertNotIn("quote", by_id["planted-1"])
        self.assertEqual(
            by_id["planted-2"]["quote"],
            {"id": "aged-1", "unresolved": True})
        reply = healed.delivered_reply("send-done1")
        self.assertIsNotNone(reply)
        self.assertNotIn("quote", reply)
        # The cleaned store persists: no forged words
        # or future quote reloads.
        self.assertNotIn(
            "FORGED WORDS", transcript_path.read_text())
        self.assertNotIn(
            "t-999", transcript_path.read_text())
        later = healed.record_transcript(
            "devon", "real next")
        reloaded = self._adapter()
        by_id = {e["id"]: e for e in reloaded._transcript}
        self.assertNotIn("quote", by_id["planted-1"])
        self.assertEqual(later["text"], "real next")

    def test_delivered_tombstone_heals_at_load(self):
        adapter = self._adapter()
        entry = adapter.record_transcript(
            "you", "delivered words")
        adapter.remember_delivered(
            "send-done1", entry, [], None)
        transcript_path = self.dir / "transcript.json"
        store = json.loads(transcript_path.read_text())
        store["outbox_cancelled"] = [
            "send-done1", "send-cancelled1"]
        store["undelivered_resolved"] = [
            "send-done1", "send-resolved1"]
        transcript_path.write_text(json.dumps(store))
        healed = self._adapter()
        # Delivered identity wins: the retry answers the
        # duplicate proof, never cancelled.
        claim, reply = healed.claim_send("send-done1")
        self.assertEqual(claim, "duplicate")
        self.assertEqual(reply["entry_id"], entry["id"])
        self.assertEqual(
            healed._outbox_cancelled, ["send-cancelled1"])
        self.assertEqual(
            healed._undelivered_resolved,
            ["send-resolved1"])
        # Honest tombstones still win at intake.
        self.assertEqual(
            healed.claim_send("send-cancelled1")[0],
            "cancelled")
        self.assertEqual(
            healed.claim_send("send-resolved1"),
            ("reserved", "undelivered_resolved"))
        # The cleaned store persists.
        store = json.loads(transcript_path.read_text())
        self.assertEqual(
            store["outbox_cancelled"], ["send-cancelled1"])
        self.assertEqual(
            store["undelivered_resolved"],
            ["send-resolved1"])


if __name__ == "__main__":
    unittest.main()
