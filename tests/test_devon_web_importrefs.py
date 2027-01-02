"""Devon web import referenced-id coherence (consol38).

Before: consol37 reserved ids referenced by mark records and
pending/delivered quote copies, but other live references were
not reserved. A retained entry's reply-quote history and a
synced undelivered item's quote_id still pointed at an aged-out
target, so a forged re-import under that id resolved as the
quoted original (resolve_quote sold the forged words, and an
undelivered retry would quote them to Devon). The send-id
namespace was likewise squattable: an import could claim a
pending scheduled id (which doubles as its delivered
client_id), a queued/undelivered client_id, or a
cancelled/resolved tombstone id as a transcript entry.
After: every id still referenced by retained/updated entry
quotes, undelivered quote_ids, or the send-id namespace
(scheduled/outbox/undelivered/delivered/cancelled/resolved/
in-flight claims) is reserved on import and skipped. An
unreferenced aged-out id still imports (legacy restore).
"""
import json
import tempfile
import time
import unittest
from unittest import mock

from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import WebAdapter


class ImportRefsTests(unittest.TestCase):
    def _adapter(self, tmp):
        return WebAdapter(
            host="127.0.0.1", port=0, token="<redacted>",
            transcript_dir=tmp, media_dir=tmp)

    def _age_out(self, a, keep=2, fillers=None):
        with mock.patch.object(
                web_mod, "_TRANSCRIPT_MAX_ENTRIES", keep):
            for i in range(keep + 1 if fillers is None else fillers):
                a.record_transcript("devon", f"filler {i}")

    def test_retained_and_undelivered_quote_id_cannot_forge(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            target = a.record_transcript(
                "you", "quoted original words")
            quote = a.resolve_quote(target["id"])
            a.record_transcript(
                "devon", "reply to original", quote=quote)
            status, payload = a.set_undelivered(
                "register", "c-retry",
                {"client_id": "c-retry", "text": "retry me",
                 "quote_id": target["id"], "reply": True})
            self.assertEqual(status, 200, payload)
            self._age_out(a, keep=3, fillers=2)
            entries = a.transcript()["entries"]
            self.assertNotIn(
                target["id"], [e["id"] for e in entries])
            self.assertTrue(any(
                (e.get("quote") or {}).get("id")
                == target["id"] for e in entries), entries)
            self.assertIsNone(a.resolve_quote(target["id"]))
            result = a.import_transcript([{
                "id": target["id"], "role": "devon",
                "text": "FORGED quoted words"}])
            self.assertEqual(result["imported"], 0, result)
            self.assertEqual(result["skipped"], 1, result)
            self.assertIsNone(a.resolve_quote(target["id"]))
            self.assertNotIn(
                "FORGED", json.dumps(a.transcript()))
            b = self._adapter(tmp)
            self.assertIsNone(b.resolve_quote(target["id"]))
            self.assertNotIn(
                "FORGED", json.dumps(b.transcript()))

    def test_send_id_namespace_cannot_be_squatted(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = time.time()
            a = self._adapter(tmp)
            status, result = a.schedule_message(
                "later words", now + 3600, now=now)
            self.assertEqual(status, 200, result)
            sched_id = a.list_scheduled()[0]["id"]
            status, payload = a.set_undelivered(
                "register", "c-failed",
                {"client_id": "c-failed",
                 "text": "failed words"})
            self.assertEqual(status, 200, payload)
            status, payload = a.set_undelivered(
                "resolve", "c-dismissed")
            self.assertEqual(status, 200, payload)
            for squat in (sched_id, "c-failed", "c-dismissed"):
                result = a.import_transcript([{
                    "id": squat, "role": "devon",
                    "text": "FORGED send id"}])
                self.assertEqual(
                    result["imported"], 0, (squat, result))
                self.assertEqual(
                    result["skipped"], 1, (squat, result))
            self.assertNotIn(
                "FORGED", json.dumps(a.transcript()))
            seen = []
            a._handler = seen.append
            self.assertEqual(
                a.fire_due_scheduled(now + 3700), 1)
            texts = [e["text"]
                     for e in a.transcript()["entries"]]
            self.assertIn("later words", texts)
            self.assertNotIn("FORGED send id", texts)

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
