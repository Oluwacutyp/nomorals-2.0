"""Devon web persisted-counter overflow tails.

Transcript seq, clear epoch and draft rev increment by
one per real event, but a persisted value at the JS
safe-int ceiling loaded unhealed: the next increment
crossed the ceiling, persisted an unsafe int, and
reload quarantined the whole transcript (seq/epoch)
or silently dropped the draft (rev).

After: counters past a ceiling no honest counter
approaches heal at load (seq falls back to the
retained rows, epoch/rev reset keeping the words),
rows past the ceiling drop, the cleaned store
persists, and honest counters stand.
"""
import json
import pathlib
import tempfile
import time
import unittest

from nomorals.social.chat.web import WebAdapter

MAX_SAFE = 9007199254740991


class CounterOverflowTests(unittest.TestCase):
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

    def _plant(self, **fields):
        path = self.dir / "transcript.json"
        store = json.loads(path.read_text())
        store.update(fields)
        path.write_text(json.dumps(store))
        return path

    def test_seq_ceiling_heals_and_transcript_survives(self):
        adapter = self._adapter()
        entry = adapter.record_transcript("you", "orig")
        path = self._plant(seq=MAX_SAFE)
        store = json.loads(path.read_text())
        store["entries"].append({
            "id": "squat", "seq": MAX_SAFE, "role": "devon",
            "text": "inflated", "ts": self.now})
        path.write_text(json.dumps(store))
        healed = self._adapter()
        sync = healed.transcript()
        self.assertEqual(
            [e["text"] for e in sync["entries"]], ["orig"])
        self.assertEqual(sync["latest_seq"], entry["seq"])
        later = healed.record_transcript("you", "next")
        self.assertEqual(later["seq"], entry["seq"] + 1)
        reloaded = self._adapter().transcript()
        self.assertEqual(
            [e["text"] for e in reloaded["entries"]],
            ["orig", "next"])
        self.assertNotIn(str(MAX_SAFE), path.read_text())

    def test_epoch_and_draft_rev_ceiling_heal(self):
        adapter = self._adapter()
        adapter.record_transcript("you", "orig")
        path = self._plant(
            epoch=MAX_SAFE,
            composer_draft={
                "rev": MAX_SAFE,
                "draft": {"text": "half-written",
                          "attach": 0}})
        healed = self._adapter()
        sync = healed.transcript()
        self.assertEqual(sync["epoch"], 0)
        self.assertEqual(
            sync["composer_draft"]["rev"], 0)
        self.assertEqual(
            sync["composer_draft"]["draft"]["text"],
            "half-written")
        status, payload = healed.set_draft(
            {"text": "finished", "attach": 0}, 0)
        self.assertEqual(status, 200)
        self.assertEqual(
            payload["composer_draft"]["rev"], 1)
        cleared = healed.clear_transcript()
        self.assertEqual(cleared["epoch"], 1)
        reloaded = self._adapter().transcript()
        self.assertEqual(reloaded["epoch"], 1)
        self.assertEqual(
            reloaded["composer_draft"]["draft"]["text"],
            "finished")
        self.assertNotIn(str(MAX_SAFE), path.read_text())

    def test_honest_counters_stand(self):
        adapter = self._adapter()
        entry = adapter.record_transcript("you", "orig")
        self._plant(
            seq=9999, epoch=5,
            composer_draft={
                "rev": 3,
                "draft": {"text": "kept", "attach": 0}})
        healed = self._adapter()
        sync = healed.transcript()
        self.assertEqual(sync["latest_seq"], 9999)
        self.assertEqual(sync["epoch"], 5)
        self.assertEqual(sync["composer_draft"]["rev"], 3)
        self.assertEqual(
            [e["id"] for e in sync["entries"]],
            [entry["id"]])
        later = healed.record_transcript("devon", "next")
        self.assertEqual(later["seq"], 10000)


if __name__ == "__main__":
    unittest.main()
