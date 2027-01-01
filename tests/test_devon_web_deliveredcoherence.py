"""Devon web delivered-dedupe coherence (audit8).

Before: the exactly-once dedupe record froze its quote snapshot
and attachment descriptors at delivery. Editing or deleting the
quoted entry (or the delivered entry itself) rewrote the
transcript only, so an outbox retry after a lost response
answered duplicate:true carrying edited-out or deleted quote
words and the old attachment caption, which the browser applied
to its local entry; clear-everywhere left both copies in the
persisted store. After: delivered records rebuild from the
current entries on edit/delete/clear, on load, and on the
duplicate reply; deleted/cleared quotes are wordless and a
deleted/cleared delivered entry returns no descriptors, while
exactly-once identity (entry_id/seq) is preserved.
"""
import json
import pathlib
import tempfile
import unittest

from nomorals.social.chat.web import WebAdapter


class DeliveredCoherenceTests(unittest.TestCase):
    def _adapter(self, tmp):
        return WebAdapter(
            host="127.0.0.1", port=0, token="t",
            transcript_dir=tmp, media_dir=tmp)

    def _delivered_reply(self, a):
        target = a.record_transcript(
            "you", "old secret words")
        descriptor = {
            "id": "m-1", "kind": "image", "name": "cat.jpg",
            "caption": "caption old words",
            "mime": "image/jpeg"}
        quote = a.resolve_quote(target["id"])
        reply = a.record_transcript(
            "you", "caption old words",
            media=[descriptor], quote=quote)
        a.remember_delivered(
            "c-retry1", reply, reply["attachments"], quote)
        return target, reply

    def _store(self, tmp):
        return pathlib.Path(
            tmp, "transcript.json").read_text()

    def test_duplicate_follows_edits(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            target, reply = self._delivered_reply(a)
            # Unchanged duplicate answers whole, as before.
            dup = a.delivered_reply("c-retry1")
            self.assertEqual(
                dup["quote"]["text"], "old secret words")
            self.assertEqual(
                dup["attachments"][0]["caption"],
                "caption old words")
            a.edit_transcript_entry(
                target["id"], "new public words")
            a.edit_transcript_entry(
                reply["id"], "caption new words")
            dup = a.delivered_reply("c-retry1")
            self.assertEqual(dup["entry_id"], reply["id"])
            self.assertEqual(
                dup["quote"]["text"], "new public words")
            self.assertIs(dup["quote"].get("edited"), True)
            self.assertEqual(
                dup["attachments"][0]["caption"],
                "caption new words")
            self.assertEqual(
                dup["media"]["caption"], "caption new words")
            raw = self._store(tmp)
            self.assertNotIn("old secret", raw)
            self.assertNotIn("caption old", raw)

    def test_duplicate_wordless_after_deletes(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            target, reply = self._delivered_reply(a)
            a.delete_transcript_entry(target["id"])
            dup = a.delivered_reply("c-retry1")
            self.assertEqual(
                dup["quote"],
                {"id": target["id"], "deleted": True})
            self.assertNotIn("old secret", json.dumps(dup))
            a.delete_transcript_entry(reply["id"])
            dup = a.delivered_reply("c-retry1")
            self.assertEqual(dup["entry_id"], reply["id"])
            self.assertNotIn("attachments", dup)
            self.assertNotIn("media", dup)
            raw = self._store(tmp)
            self.assertNotIn("old secret", raw)
            self.assertNotIn("caption old", raw)

    def test_duplicate_wordless_after_clear(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            target, reply = self._delivered_reply(a)
            a.clear_transcript()
            dup = a.delivered_reply("c-retry1")
            # Exactly-once identity survives the clear; the
            # words and descriptors do not.
            self.assertEqual(dup["entry_id"], reply["id"])
            self.assertEqual(
                dup["quote"],
                {"id": target["id"], "unresolved": True})
            self.assertNotIn("attachments", dup)
            self.assertNotIn("media", dup)
            raw = self._store(tmp)
            self.assertNotIn("old secret", raw)
            self.assertNotIn("caption old", raw)

    def test_load_rebuilds_claimed_copies(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            target, reply = self._delivered_reply(a)
            a.edit_transcript_entry(
                target["id"], "new public words")
            a.edit_transcript_entry(
                reply["id"], "caption new words")
            # A stale/forged store copy must not resurrect
            # words the current entries no longer carry.
            path = pathlib.Path(tmp, "transcript.json")
            data = json.loads(path.read_text())
            data["delivered"][0]["quote"]["text"] = (
                "forged secret words")
            data["delivered"][0]["attachments"][0][
                "caption"] = "forged caption words"
            path.write_text(json.dumps(data))
            again = self._adapter(tmp)
            dup = again.delivered_reply("c-retry1")
            self.assertEqual(
                dup["quote"]["text"], "new public words")
            self.assertEqual(
                dup["attachments"][0]["caption"],
                "caption new words")
            self.assertNotIn("forged", json.dumps(dup))


if __name__ == "__main__":
    unittest.main()
