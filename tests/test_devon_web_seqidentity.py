"""Devon web seq identity tails.

The read door refuses a read_seq past the latest synced
message, but persisted seq-bearing rows were outside that
law at load: a future update seq inflated the transcript
seq itself, a future read_seq then suppressed unread for
messages not yet recorded (and max-merge refused the real
read), and a delivered dedupe record naming the future
entry the inflated seq minted next answered a real send
as an already-delivered duplicate.

After: future updates/delivered rows drop at load, the
read seq clamps to the latest real seq, the cleaned store
persists, and honest rows stand.
"""
import json
import pathlib
import tempfile
import time
import unittest

from nomorals.social.chat.web import WebAdapter


class SeqIdentityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = pathlib.Path(self.tmp.name)
        self.now = time.time()

    def _adapter(self):
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token="probe-token",
            transcript_dir=str(self.dir),
            media_dir=str(self.dir))
        adapter._handler = lambda message: None
        return adapter

    def _plant(self, adapter, entry):
        adapter.remember_delivered(
            "honest-send", entry, [], None)
        self.assertEqual(
            adapter.set_read_seq(entry["seq"])[0], 200)
        path = self.dir / "transcript.json"
        store = json.loads(path.read_text())
        store["read_seq"] = 9999
        store["updates"] = [{
            "seq": 9997, "kind": "edit",
            "entry": dict(entry, text="forged edit")}]
        store["delivered"].append({
            "client_id": "squat-send",
            "entry_id": "t-9998", "seq": 9998,
            "ts": self.now})
        path.write_text(json.dumps(store))

    def test_future_seq_rows_heal_at_load(self):
        adapter = self._adapter()
        entry = adapter.record_transcript("you", "orig")
        self._plant(adapter, entry)
        healed = self._adapter()
        self.assertEqual(
            healed._transcript_seq, entry["seq"])
        self.assertEqual(healed._read_seq, entry["seq"])
        self.assertEqual(healed._transcript_updates, [])
        self.assertEqual(
            [r["client_id"] for r in healed._delivered],
            ["honest-send"])
        raw = (self.dir / "transcript.json").read_text()
        self.assertNotIn("squat-send", raw)
        self.assertNotIn("9997", raw)
        self.assertNotIn("9999", raw)

    def test_later_entry_is_unread_and_not_duplicate(self):
        adapter = self._adapter()
        entry = adapter.record_transcript("you", "orig")
        self._plant(adapter, entry)
        healed = self._adapter()
        later = healed.record_transcript(
            "devon", "new unread words")
        self.assertEqual(later["seq"], entry["seq"] + 1)
        self.assertLess(healed._read_seq, later["seq"])
        self.assertIsNone(
            healed.delivered_reply("squat-send"))
        self.assertEqual(
            healed.set_read_seq(later["seq"])[0], 200)
        self.assertEqual(healed._read_seq, later["seq"])

    def test_honest_rows_stand(self):
        adapter = self._adapter()
        entry = adapter.record_transcript("you", "orig")
        self._plant(adapter, entry)
        healed = self._adapter()
        reply = healed.delivered_reply("honest-send")
        self.assertTrue(reply["duplicate"])
        self.assertEqual(reply["entry_id"], entry["id"])
        sync = healed.transcript()
        self.assertEqual(sync["latest_seq"], entry["seq"])
        self.assertEqual(sync["read_seq"], entry["seq"])
        self.assertEqual(
            [e["text"] for e in sync["entries"]], ["orig"])


if __name__ == "__main__":
    unittest.main()
