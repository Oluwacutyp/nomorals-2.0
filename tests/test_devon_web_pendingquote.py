"""Devon web pending-quote coherence (audit7).

Before: a scheduled reply and the synced composer draft each
froze their quote snapshot at schedule/draft time. Editing or
deleting the quoted entry rewrote transcript quote snapshots
only, so the scheduled panel/search still matched the old
words, firing sent the edited-out (or deleted) words to Devon
as the quote, and the draft restored them on other devices.
Clear-everywhere left the words in both pending stores too.
After: pending quotes rebuild from the current entry on
edit/delete/clear, on list/sync reads, on draft save, and at
fire time; deleted/unresolved quotes are wordless and firing
never crashes on them.
"""
import json
import pathlib
import tempfile
import time
import unittest

from nomorals.social.chat.web import WebAdapter


class PendingQuoteTests(unittest.TestCase):
    def _adapter(self, tmp):
        return WebAdapter(
            host="127.0.0.1", port=0, token="t",
            transcript_dir=tmp, media_dir=tmp)

    def _schedule_quote(self, a, entry, now):
        quote = a.resolve_quote(entry["id"])
        status, result = a.schedule_message(
            "reply later", now + 3600, quote=quote, now=now)
        self.assertEqual(status, 200, result)
        return result["scheduled_item"]["id"]

    def test_scheduled_quote_follows_edit_then_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = time.time()
            a = self._adapter(tmp)
            entry = a.record_transcript(
                "you", "old secret words")
            self._schedule_quote(a, entry, now)
            a.edit_transcript_entry(
                entry["id"], "new public words")
            item = a.list_scheduled()[0]
            self.assertEqual(
                item["quote"]["text"], "new public words")
            self.assertIs(item["quote"].get("edited"), True)
            self.assertNotIn(
                "old secret", json.dumps(item))
            # Persisted store carries no edited-out words.
            raw = pathlib.Path(
                tmp, "scheduled.json").read_text()
            self.assertNotIn("old secret", raw)
            # Delete: quote goes wordless everywhere, and
            # firing sends no quoted words (and no crash).
            a.delete_transcript_entry(entry["id"])
            item = a.list_scheduled()[0]
            self.assertEqual(
                item["quote"],
                {"id": entry["id"], "deleted": True})
            raw = pathlib.Path(
                tmp, "scheduled.json").read_text()
            self.assertNotIn("new public", raw)
            seen = []
            a._handler = seen.append
            self.assertEqual(
                a.fire_due_scheduled(now + 3700), 1)
            self.assertEqual(len(seen), 1)
            self.assertNotIn("quoted_text", seen[0].meta)
            fired = a.transcript()["entries"][-1]
            self.assertEqual(fired["text"], "reply later")
            self.assertEqual(
                fired["quote"],
                {"id": entry["id"], "deleted": True})

    def test_scheduled_quote_rebuilt_at_fire_and_clear(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = time.time()
            a = self._adapter(tmp)
            entry = a.record_transcript(
                "you", "words before clear")
            self._schedule_quote(a, entry, now)
            a.clear_transcript()
            item = a.list_scheduled()[0]
            self.assertEqual(
                item["quote"],
                {"id": entry["id"], "unresolved": True})
            raw = pathlib.Path(
                tmp, "scheduled.json").read_text()
            self.assertNotIn("words before clear", raw)
            seen = []
            a._handler = seen.append
            self.assertEqual(
                a.fire_due_scheduled(now + 3700), 1)
            self.assertNotIn("quoted_text", seen[0].meta)

    def test_draft_quote_follows_edit_delete_and_save(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            entry = a.record_transcript(
                "you", "draft old secret")
            quote = a.resolve_quote(entry["id"])
            status, payload = a.set_draft(
                {"text": "half written", "quote": quote,
                 "attach": 0}, 0)
            self.assertEqual(status, 200, payload)
            rev = payload["composer_draft"]["rev"]
            a.edit_transcript_entry(
                entry["id"], "draft new words")
            held = a.transcript()["composer_draft"]
            self.assertEqual(
                held["draft"]["quote"]["text"],
                "draft new words")
            self.assertNotIn(
                "old secret", json.dumps(held))
            # A stale device re-saving the old snapshot at
            # the same revision cannot resurrect it.
            status, payload = a.set_draft(
                {"text": "half written", "quote": quote,
                 "attach": 0}, rev)
            self.assertEqual(status, 200, payload)
            held = a.transcript()["composer_draft"]
            self.assertEqual(
                held["draft"]["quote"]["text"],
                "draft new words")
            # Delete: wordless in sync and in the store.
            a.delete_transcript_entry(entry["id"])
            held = a.transcript()["composer_draft"]
            self.assertEqual(
                held["draft"]["quote"],
                {"id": entry["id"], "deleted": True})
            raw = pathlib.Path(
                tmp, "transcript.json").read_text()
            self.assertNotIn("draft new words", raw)
            self.assertNotIn("old secret", raw)

    def test_claimed_pending_quote_never_trusted(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = time.time()
            a = self._adapter(tmp)
            entry = a.record_transcript(
                "devon", "real devon words")
            forged = {"id": entry["id"], "role": "devon",
                      "text": "forged words"}
            status, result = a.schedule_message(
                "later", now + 3600, quote=forged, now=now)
            self.assertEqual(status, 200, result)
            self.assertEqual(
                result["scheduled_item"]["quote"]["text"],
                "real devon words")
            status, payload = a.set_draft(
                {"text": "x", "quote": forged, "attach": 0},
                0)
            self.assertEqual(status, 200, payload)
            self.assertEqual(
                payload["composer_draft"]["draft"]
                ["quote"]["text"], "real devon words")
            # Unknown id: unresolved, never the claimed words.
            ghost = {"id": "t-ghost", "role": "you",
                     "text": "ghost words"}
            status, payload = a.set_draft(
                {"text": "y", "quote": ghost, "attach": 0},
                payload["composer_draft"]["rev"])
            self.assertEqual(status, 200, payload)
            self.assertEqual(
                payload["composer_draft"]["draft"]["quote"],
                {"id": "t-ghost", "unresolved": True})


if __name__ == "__main__":
    unittest.main()
