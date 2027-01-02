"""Devon web seq-uniqueness / mark-seq identity tails.

Entries and edit/delete updates share one seq space: the
sync cursor and page bound are seqs, so a persisted second
row at an already-used seq was silently skipped forever
(a page cut at that seq answered next_after == that seq,
and the next fetch past it never returned the twin).
Mark rows (pins/saved/reactions/reminders) carry their
target's seq for the this-browser clear floor, but a
persisted future seq loaded unhealed, so an aged-out mark
escaped the floor that hides cleared words here.

After: duplicate entry/update seqs drop at load (the
t-<seq> copy wins an entry tie), retained marks take
their entry's seq, aged marks clamp to the latest real
seq, the cleaned store persists, honest rows stand.
"""
import json
import pathlib
import tempfile
import time
import unittest

from nomorals.social.chat.web import WebAdapter


class SeqUniqueTests(unittest.TestCase):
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

    def _plant(self, adapter, entry, second):
        path = self.dir / "transcript.json"
        store = json.loads(path.read_text())
        store["entries"].append({
            "id": "squat", "seq": entry["seq"],
            "role": "devon", "text": "forged same seq",
            "ts": self.now})
        store["updates"] = [{
            "seq": second["seq"], "kind": "edit",
            "entry": dict(entry, text="forged edit")}, {
            "seq": second["seq"], "kind": "delete",
            "entry": dict(entry, text="", deleted=True)}]
        store["pins"] = [
            {"id": "aged-pin", "seq": 9999,
             "pinned_ts": self.now},
            {"id": entry["id"], "seq": 9996,
             "pinned_ts": self.now}]
        store["saved"] = [{"id": "aged-saved", "seq": 9998,
                           "saved_ts": self.now}]
        store["reactions"] = [{
            "id": "aged-react", "seq": 9997,
            "emoji": "\U0001f525", "reacted_ts": self.now}]
        path.write_text(json.dumps(store))
        (self.dir / "reminders.json").write_text(json.dumps({
            "version": 1, "reminders": [{
                "reminder_id": "rem-1", "id": "aged-pin",
                "seq": 9995, "remind_at": self.now + 3600,
                "created_ts": self.now}]}))

    def test_duplicate_seq_rows_drop_at_load(self):
        adapter = self._adapter()
        entry = adapter.record_transcript("you", "orig")
        second = adapter.record_transcript("you", "second")
        self._plant(adapter, entry, second)
        healed = self._adapter()
        sync = healed.transcript()
        self.assertEqual(
            [e["text"] for e in sync["entries"]],
            ["orig", "second"])
        self.assertEqual(sync["updates"], [])
        page = healed.transcript(limit=1)
        self.assertTrue(page["has_more"])
        rest = healed.transcript(after=page["next_after"])
        self.assertEqual(
            [e["text"] for e in rest["entries"]], ["second"])
        raw = (self.dir / "transcript.json").read_text()
        self.assertNotIn("forged same seq", raw)
        self.assertNotIn("forged edit", raw)

    def test_mark_seq_heals_to_real_seq(self):
        adapter = self._adapter()
        entry = adapter.record_transcript("you", "orig")
        second = adapter.record_transcript("you", "second")
        self._plant(adapter, entry, second)
        healed = self._adapter()
        sync = healed.transcript()
        pins = {p["id"]: p for p in sync["pins"]}
        self.assertEqual(pins["aged-pin"]["seq"],
                         second["seq"])
        self.assertEqual(pins[entry["id"]]["seq"],
                         entry["seq"])
        self.assertEqual(sync["saved"][0]["seq"],
                         second["seq"])
        self.assertEqual(sync["reactions"][0]["seq"],
                         second["seq"])
        self.assertEqual(sync["reminders"][0]["seq"],
                         second["seq"])
        raw = (self.dir / "transcript.json").read_text()
        for forged in ("9999", "9998", "9997", "9996"):
            self.assertNotIn(forged, raw)
        raw_rem = (self.dir / "reminders.json").read_text()
        self.assertNotIn("9995", raw_rem)

    def test_honest_rows_stand(self):
        adapter = self._adapter()
        entry = adapter.record_transcript("you", "orig")
        status, _ = adapter.edit_transcript_entry(
            entry["id"], "orig edited")
        self.assertEqual(status, 200)
        adapter.set_pin(entry["id"], True)
        healed = self._adapter()
        sync = healed.transcript()
        self.assertEqual(
            [e["text"] for e in sync["entries"]],
            ["orig edited"])
        self.assertEqual(len(sync["updates"]), 1)
        self.assertEqual(sync["pins"][0]["seq"],
                         entry["seq"])
        later = healed.record_transcript("devon", "next")
        self.assertEqual(later["seq"],
                         sync["latest_seq"] + 1)


if __name__ == "__main__":
    unittest.main()
