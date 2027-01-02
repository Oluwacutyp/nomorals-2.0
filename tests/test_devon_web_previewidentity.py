"""Devon web synced-preview identity tails.

The outbox (queued) and undelivered (failed) previews share
the send-id namespace with scheduled sends, reminders and
delivered dedupe records, but identity was per-store only:
``resolve`` tombstoned any id it was handed -- a pending
scheduled id (silently dropped on the next restart), a
queued outbox id (its retry then refused at intake while
the preview still showed queued), a reminder or delivered
id. Registering a failed send for a queued or cancelled id
resurrected it beside the other preview, and a persisted
store loaded previews under their own tombstones, both
previews for one id, and never healed the store.

After: resolve refuses live identities in words and
tombstones nothing; register refuses the other preview /
a cancel tombstone; load drops tombstoned, delivered and
cross-preview rows (the failed record wins over the stale
queued preview) and persists the cleaned store.
"""
import json
import pathlib
import tempfile
import time
import unittest

from nomorals.social.chat.web import WebAdapter


class PreviewIdentityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = pathlib.Path(self.tmp.name)
        self.now = time.time()

    def _adapter(self):
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token="x",
            transcript_dir=str(self.dir))
        adapter._handler = lambda message: None
        return adapter

    def test_resolve_never_tombstones_live_identities(self):
        adapter = self._adapter()
        entry = adapter.record_transcript("you", "orig")
        status, payload = adapter.schedule_message(
            "sched words", self.now + 3600)
        self.assertEqual(status, 200)
        sched_id = payload["scheduled_item"]["id"]
        status, payload = adapter.add_reminder(
            entry["id"], self.now + 3600)
        self.assertEqual(status, 200)
        reminder_id = payload["reminder"]["reminder_id"]
        self.assertEqual(adapter.set_outbox(
            "register", "queued-1",
            {"client_id": "queued-1",
             "preview": "hi"})[0], 200)
        adapter.remember_delivered(
            "delivered-1", entry, [], None)
        for live_id in (sched_id, reminder_id, "queued-1",
                        "delivered-1"):
            status, _ = adapter.set_undelivered(
                "resolve", live_id)
            self.assertEqual(status, 409, live_id)
        self.assertEqual(adapter._undelivered_resolved, [])
        # The queued send still claims; the scheduled send
        # and reminder stay pending.
        self.assertEqual(
            adapter.claim_send("queued-1")[0], "claimed")
        adapter.release_send_claim("queued-1")
        self.assertEqual(
            [i["id"] for i in adapter.list_scheduled()],
            [sched_id])
        self.assertEqual(len(adapter.list_reminders()), 1)
        # A genuinely failed send still resolves.
        self.assertEqual(adapter.set_undelivered(
            "register", "failed-1",
            {"client_id": "failed-1",
             "text": "failed"})[0], 200)
        self.assertEqual(adapter.set_undelivered(
            "resolve", "failed-1")[0], 200)
        self.assertEqual(
            adapter._undelivered_resolved, ["failed-1"])

    def test_register_refuses_other_preview(self):
        adapter = self._adapter()
        self.assertEqual(adapter.set_outbox(
            "register", "queued-1",
            {"client_id": "queued-1",
             "preview": "hi"})[0], 200)
        self.assertEqual(adapter.set_undelivered(
            "register", "queued-1",
            {"client_id": "queued-1",
             "text": "failed"})[0], 409)
        self.assertEqual(adapter.set_outbox(
            "cancel", "cancel-1")[0], 200)
        self.assertEqual(adapter.set_undelivered(
            "register", "cancel-1",
            {"client_id": "cancel-1",
             "text": "failed"})[0], 409)
        self.assertEqual(adapter.set_undelivered(
            "register", "failed-1",
            {"client_id": "failed-1",
             "text": "failed"})[0], 200)
        self.assertEqual(adapter.set_outbox(
            "register", "failed-1",
            {"client_id": "failed-1",
             "preview": "hi"})[0], 409)
        self.assertEqual(
            [i["client_id"]
             for i in adapter._undelivered_items],
            ["failed-1"])
        self.assertEqual(
            [i["client_id"] for i in adapter._outbox_items],
            ["queued-1"])

    def test_load_heals_preview_identity(self):
        transcript = {
            "version": 1, "seq": 1, "epoch": 0,
            "entries": [{"id": "t-1", "role": "you",
                         "text": "orig", "seq": 1,
                         "ts": self.now}],
            "outbox_items": [
                {"client_id": "gone-1",
                 "preview": "queued gone"},
                {"client_id": "both-1",
                 "preview": "queued both"},
                {"client_id": "keep-1", "preview": "keep"}],
            "outbox_cancelled": ["gone-1"],
            "undelivered_items": [
                {"client_id": "both-1",
                 "text": "failed both"},
                {"client_id": "dismissed-1",
                 "text": "dismissed"},
                {"client_id": "gone-1",
                 "text": "cancelled failed"}],
            "undelivered_resolved": ["dismissed-1"]}
        (self.dir / "transcript.json").write_text(
            json.dumps(transcript))
        adapter = self._adapter()
        self.assertEqual(
            [i["client_id"] for i in adapter._outbox_items],
            ["keep-1"])
        self.assertEqual(
            [i["client_id"]
             for i in adapter._undelivered_items],
            ["both-1"])
        stored = json.loads(
            (self.dir / "transcript.json").read_text())
        self.assertEqual(
            [i["client_id"] for i in stored["outbox_items"]],
            ["keep-1"])
        self.assertEqual(
            [i["client_id"]
             for i in stored["undelivered_items"]],
            ["both-1"])


if __name__ == "__main__":
    unittest.main()
