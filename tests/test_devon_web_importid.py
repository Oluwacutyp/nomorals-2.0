"""Devon web import id-squat coherence (consol36).

Before: import deduped only against retained ids, so a
browser could preplant a future server id (``t-<seq>``) or a
pending reminder id. The real entry later recorded under the
same id: two entries shared one id, quote/edit resolved the
forged first copy, pin snapshots resolved the real last copy,
and restart load dedupe dropped the real entry, keeping the
forged words. After: future server ids and pending reminder
ids are skipped on import, recording always mints a unique
id even against a squatted store, and load keeps the later
real copy of a duplicated id.
"""
import json
import pathlib
import tempfile
import time
import unittest

from nomorals.social.chat.web import WebAdapter


class ImportIdSquatTests(unittest.TestCase):
    def _adapter(self, tmp):
        return WebAdapter(
            host="127.0.0.1", port=0, token="test-token",
            transcript_dir=tmp, media_dir=tmp)

    def test_future_server_id_import_cannot_squat(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            a.record_transcript("you", "first real")
            result = a.import_transcript([{
                "id": "t-3", "role": "devon",
                "text": "FORGED future words"}])
            self.assertEqual(result["imported"], 0, result)
            self.assertEqual(result["skipped"], 1, result)
            # The id matching the seq import itself assigns
            # is not future: it can never collide later.
            result = a.import_transcript([{
                "id": "t-2", "role": "devon",
                "text": "legacy second"}])
            self.assertEqual(result["imported"], 1, result)
            real = a.record_transcript(
                "you", "real third words")
            self.assertEqual(real["id"], "t-3")
            entries = a.transcript()["entries"]
            self.assertEqual(
                len({e["id"] for e in entries}), len(entries))
            self.assertEqual(
                a.resolve_quote("t-3")["text"],
                "real third words")
            status, payload = a.edit_transcript_entry(
                "t-3", "real third edited")
            self.assertEqual(status, 200, payload)
            b = self._adapter(tmp)
            texts = [e["text"]
                     for e in b.transcript()["entries"]]
            self.assertIn("real third edited", texts)
            self.assertNotIn("FORGED future words", texts)

    def test_pending_reminder_id_import_cannot_squat(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = time.time()
            a = self._adapter(tmp)
            target = a.record_transcript(
                "you", "remind target")
            status, payload = a.add_reminder(
                target["id"], now + 3600, now=now)
            self.assertEqual(status, 200, payload)
            rid = payload["reminder"]["reminder_id"]
            result = a.import_transcript([{
                "id": rid, "role": "devon",
                "text": "FORGED reminder words"}])
            self.assertEqual(result["imported"], 0, result)
            self.assertEqual(result["skipped"], 1, result)
            self.assertEqual(
                a.fire_due_reminders(now + 3700), 1)
            entries = a.transcript()["entries"]
            self.assertEqual(
                len({e["id"] for e in entries}), len(entries))
            fired = [e for e in entries if e["id"] == rid]
            self.assertEqual(len(fired), 1)
            self.assertIn("remind target", fired[0]["text"])
            b = self._adapter(tmp)
            texts = [e["text"]
                     for e in b.transcript()["entries"]]
            self.assertTrue(any(
                "remind target" in t and "Reminder" in t
                for t in texts), texts)
            self.assertNotIn(
                "FORGED reminder words", texts)

    def test_squatted_store_loads_real_and_records_unique(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            a.record_transcript("you", "first real")
            tpath = pathlib.Path(tmp, "transcript.json")
            data = json.loads(tpath.read_text())
            data["seq"] = 4
            data["entries"] = [
                {"id": "t-1", "seq": 1, "role": "you",
                 "text": "first real", "ts": 1},
                {"id": "t-3", "seq": 2, "role": "devon",
                 "text": "FORGED future words", "ts": 2},
                {"id": "t-3", "seq": 3, "role": "you",
                 "text": "real third words", "ts": 3},
                {"id": "t-5", "seq": 4, "role": "devon",
                 "text": "FORGED fifth words", "ts": 4},
            ]
            tpath.write_text(json.dumps(data))
            b = self._adapter(tmp)
            entries = b.transcript()["entries"]
            self.assertEqual(
                [e["text"] for e in entries],
                ["first real", "real third words",
                 "FORGED fifth words"])
            real = b.record_transcript(
                "you", "real fifth words")
            self.assertNotEqual(real["id"], "t-5")
            entries = b.transcript()["entries"]
            self.assertEqual(
                len({e["id"] for e in entries}), len(entries))
            self.assertEqual(
                b.resolve_quote(real["id"])["text"],
                "real fifth words")
            status, payload = b.edit_transcript_entry(
                real["id"], "real fifth edited")
            self.assertEqual(status, 200, payload)


if __name__ == "__main__":
    unittest.main()
