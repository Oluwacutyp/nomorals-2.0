"""Devon web import aged-out mark coherence (consol37).

Before: import deduped only against retained ids, so once a
pinned/saved/reacted/reminded entry aged out of the retained
window, a browser could re-import a forged entry under the
same id. The wordless unavailable pin/saved/reminder
snapshots rebuilt from the forged entry and sold its words as
the marked original, the reminder fired quoting them, and a
pending scheduled/draft quote that trim had made unresolved
resolved the forged words into the pending send. After: ids
still referenced by mark records or pending/delivered quote
copies are reserved on import (the consol36 reserved-id law),
so the forged entry is skipped and every copy stays wordless.
An unreferenced aged-out id still imports (legacy restore).
"""
import json
import tempfile
import time
import unittest
from unittest import mock

from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import WebAdapter


class ImportMarksTests(unittest.TestCase):
    def _adapter(self, tmp):
        return WebAdapter(
            host="127.0.0.1", port=0, token="x",
            transcript_dir=tmp, media_dir=tmp)

    def _age_out(self, a):
        with mock.patch.object(
                web_mod, "_TRANSCRIPT_MAX_ENTRIES", 2):
            for i in range(3):
                a.record_transcript("devon", f"filler {i}")

    def test_marked_aged_out_id_import_cannot_forge(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = time.time()
            a = self._adapter(tmp)
            target = a.record_transcript(
                "you", "marked original words")
            for status, payload in (
                    a.set_pin(target["id"], True),
                    a.set_saved(target["id"], True),
                    a.set_reaction(target["id"], "🔥"),
                    a.add_reminder(
                        target["id"], now + 3600, now=now)):
                self.assertEqual(status, 200, payload)
            self._age_out(a)
            snap = a.transcript()
            self.assertTrue(snap["pins"][0]["unavailable"])
            self.assertTrue(snap["saved"][0]["unavailable"])
            result = a.import_transcript([{
                "id": target["id"], "role": "devon",
                "text": "FORGED marked words"}])
            self.assertEqual(result["imported"], 0, result)
            self.assertEqual(result["skipped"], 1, result)
            snap = a.transcript()
            self.assertNotIn(
                "FORGED", json.dumps(snap))
            self.assertTrue(snap["pins"][0]["unavailable"])
            self.assertTrue(snap["saved"][0]["unavailable"])
            self.assertEqual(
                snap["reactions"][0]["seq"], target["seq"])
            self.assertEqual(a.fire_due_reminders(now + 3700), 1)
            texts = [e["text"]
                     for e in a.transcript()["entries"]]
            self.assertNotIn("FORGED marked words", texts)
            self.assertTrue(any(
                "no longer in the synced transcript" in t
                for t in texts), texts)
            b = self._adapter(tmp)
            self.assertNotIn(
                "FORGED", json.dumps(b.transcript()))

    def test_pending_quote_aged_out_id_import_cannot_forge(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = time.time()
            a = self._adapter(tmp)
            target = a.record_transcript(
                "you", "pending original words")
            quote = a.resolve_quote(target["id"])
            status, result = a.schedule_message(
                "reply later", now + 3600,
                quote=quote, now=now)
            self.assertEqual(status, 200, result)
            status, payload = a.set_draft(
                {"text": "half written", "quote": quote,
                 "attach": 0}, 0)
            self.assertEqual(status, 200, payload)
            self._age_out(a)
            result = a.import_transcript([{
                "id": target["id"], "role": "devon",
                "text": "FORGED pending words"}])
            self.assertEqual(result["imported"], 0, result)
            self.assertEqual(result["skipped"], 1, result)
            seen = []
            a._handler = seen.append
            self.assertEqual(
                a.fire_due_scheduled(now + 3700), 1)
            self.assertNotIn("quoted_text", seen[0].meta)
            held = a.transcript()["composer_draft"]
            self.assertEqual(
                held["draft"]["quote"],
                {"id": target["id"], "unresolved": True})
            self.assertNotIn(
                "FORGED", json.dumps(a.transcript()))

    def test_unreferenced_aged_out_id_still_imports(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            target = a.record_transcript(
                "you", "plain original words")
            self._age_out(a)
            result = a.import_transcript([{
                "id": target["id"], "role": "you",
                "text": "plain original words"}])
            self.assertEqual(result["imported"], 1, result)
            texts = [e["text"]
                     for e in a.transcript()["entries"]]
            self.assertIn("plain original words", texts)
