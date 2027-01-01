"""Devon web trim pending-quote coherence (consol35).

Before: pending quotes (scheduled sends, synced draft) rebuilt
on edit/delete/clear and on list/sync/fire reads, but a trim
that aged the quoted entry out of the retained window never
rewrote the stored copies: scheduled.json/transcript.json kept
the aged-out words, and reschedule/schedule-add responses
carried them raw when no transcript sync had intervened.
After: trim rebuilds pending quotes (aged-out = unresolved,
wordless) and persists the scheduled store; load-time trim /
scheduled load clean their stores too. A retained entry's own
reply-quote history is untouched.
"""
import json
import pathlib
import tempfile
import time
import unittest
from unittest import mock

from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import WebAdapter


class TrimPendingQuoteTests(unittest.TestCase):
    def _adapter(self, tmp):
        return WebAdapter(
            host="127.0.0.1", port=0, token="t",
            transcript_dir=tmp, media_dir=tmp)

    def _pending_quote(self, a, now):
        target = a.record_transcript(
            "you", "aged secret words")
        quote = a.resolve_quote(target["id"])
        status, result = a.schedule_message(
            "reply later", now + 3600, quote=quote, now=now)
        self.assertEqual(status, 200, result)
        status, payload = a.set_draft(
            {"text": "half written", "quote": quote,
             "attach": 0}, 0)
        self.assertEqual(status, 200, payload)
        return target, result["scheduled_item"]["id"]

    def test_trim_ages_out_pending_quotes_everywhere(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = time.time()
            a = self._adapter(tmp)
            target, sid = self._pending_quote(a, now)
            with mock.patch.object(
                    web_mod, "_TRANSCRIPT_MAX_ENTRIES", 2):
                for i in range(3):
                    a.record_transcript(
                        "devon", f"filler {i}")
            # No transcript sync between trim and these doors:
            # raw stored copies must already be wordless.
            status, payload = a.reschedule_scheduled(
                sid, now + 7200, now=now)
            self.assertEqual(status, 200, payload)
            self.assertNotIn(
                "aged secret", json.dumps(payload))
            self.assertEqual(
                payload["scheduled_item"]["quote"],
                {"id": target["id"], "unresolved": True})
            status, payload = a.schedule_message(
                "another", now + 8000, now=now)
            self.assertEqual(status, 200, payload)
            self.assertNotIn(
                "aged secret", json.dumps(payload))
            for name in ("transcript.json",
                         "scheduled.json"):
                raw = pathlib.Path(tmp, name).read_text()
                self.assertNotIn("aged secret", raw, name)
            held = a.transcript()["composer_draft"]
            self.assertEqual(
                held["draft"]["quote"],
                {"id": target["id"], "unresolved": True})
            seen = []
            a._handler = seen.append
            self.assertEqual(
                a.fire_due_scheduled(now + 7300), 1)
            self.assertNotIn("quoted_text", seen[0].meta)

    def test_load_cleans_stale_pending_quote_stores(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = time.time()
            a = self._adapter(tmp)
            target, sid = self._pending_quote(a, now)
            # Simulate stores written before the trim law:
            # quoted entry gone from the transcript file,
            # pending copies still carrying its words.
            tpath = pathlib.Path(tmp, "transcript.json")
            data = json.loads(tpath.read_text())
            data["entries"] = [
                e for e in data["entries"]
                if e["id"] != target["id"]]
            tpath.write_text(json.dumps(data))
            b = self._adapter(tmp)
            self.assertEqual(
                b.list_scheduled()[0]["quote"],
                {"id": target["id"], "unresolved": True})
            held = b.transcript()["composer_draft"]
            self.assertEqual(
                held["draft"]["quote"],
                {"id": target["id"], "unresolved": True})
            for name in ("transcript.json",
                         "scheduled.json"):
                raw = pathlib.Path(tmp, name).read_text()
                self.assertNotIn("aged secret", raw, name)

    def test_retained_quote_history_and_pending_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = time.time()
            a = self._adapter(tmp)
            target = a.record_transcript(
                "you", "history words")
            quote = a.resolve_quote(target["id"])
            a.record_transcript(
                "you", "replying", quote=quote)
            status, result = a.schedule_message(
                "later", now + 3600, quote=quote, now=now)
            self.assertEqual(status, 200, result)
            with mock.patch.object(
                    web_mod, "_TRANSCRIPT_MAX_ENTRIES", 3):
                a.record_transcript("devon", "filler 0")
                a.record_transcript("devon", "filler 1")
            entries = a.transcript()["entries"]
            quoting = [e for e in entries
                       if e["text"] == "replying"]
            self.assertEqual(len(quoting), 1)
            # The retained reply keeps its quote history;
            # only the pending copy goes unresolved.
            self.assertEqual(
                quoting[0]["quote"]["text"],
                "history words")
            self.assertEqual(
                a.list_scheduled()[0]["quote"],
                {"id": target["id"], "unresolved": True})


if __name__ == "__main__":
    unittest.main()
