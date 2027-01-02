"""Devon web import batch quote order (consol40).

Before: an imported reply whose quoted target arrived later
in the same import batch kept an unresolved quote in the
live synced transcript (and in the persisted store) even
though the target was imported by that same batch; the
quote only regained its words after a restart rebuilt it
on load, or after the target was edited. A cycle of two
imported entries quoting each other resolved only the
second. After: quotes resolve against the whole batch
before trim/persist, so order inside the batch does not
matter; claimed quote words still never enter (the server
snapshot of the imported target replaces them), and a
quote whose target is not in the batch or the retained
transcript stays unresolved.
"""
import json
import tempfile
import unittest
from nomorals.social.chat.web import WebAdapter


class ImportBatchQuoteTests(unittest.TestCase):
    def _adapter(self, tmp):
        return WebAdapter(
            host="127.0.0.1", port=0, token="x",
            transcript_dir=tmp, media_dir=tmp)

    def _by_id(self, a):
        return {e["id"]: e
                for e in a.transcript()["entries"]}

    def test_reply_before_target_resolves_live(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            result = a.import_transcript([
                {"id": "reply-1", "role": "devon",
                 "text": "reply words",
                 "quote": {"id": "orig-1", "role": "you",
                           "text": "CLAIMED words"}},
                {"id": "orig-1", "role": "you",
                 "text": "original words"},
            ])
            self.assertEqual(result["imported"], 2, result)
            entries = self._by_id(a)
            self.assertEqual(
                entries["reply-1"].get("quote"),
                {"id": "orig-1", "role": "you",
                 "text": "original words"})
            self.assertNotIn(
                "CLAIMED", json.dumps(a.transcript()))
            b = self._adapter(tmp)
            self.assertEqual(
                self._by_id(b)["reply-1"].get("quote"),
                {"id": "orig-1", "role": "you",
                 "text": "original words"})

    def test_cycle_and_missing_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            result = a.import_transcript([
                {"id": "cyc-a", "role": "you",
                 "text": "cycle a words",
                 "quote": {"id": "cyc-b", "role": "devon",
                           "text": "CLAIMED b"}},
                {"id": "cyc-b", "role": "devon",
                 "text": "cycle b words",
                 "quote": {"id": "cyc-a", "role": "you",
                           "text": "CLAIMED a"}},
                {"id": "reply-9", "role": "devon",
                 "text": "reply to nobody",
                 "quote": {"id": "gone-1", "role": "you",
                           "text": "CLAIMED gone"}},
            ])
            self.assertEqual(result["imported"], 3, result)
            entries = self._by_id(a)
            self.assertEqual(
                entries["cyc-a"].get("quote"),
                {"id": "cyc-b", "role": "devon",
                 "text": "cycle b words"})
            self.assertEqual(
                entries["cyc-b"].get("quote"),
                {"id": "cyc-a", "role": "you",
                 "text": "cycle a words"})
            self.assertEqual(
                entries["reply-9"].get("quote"),
                {"id": "gone-1", "unresolved": True})
            self.assertNotIn(
                "CLAIMED", json.dumps(a.transcript()))

    def test_duplicate_target_later_resolves_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            result = a.import_transcript([
                {"id": "reply-1", "role": "devon",
                 "text": "reply words",
                 "quote": {"id": "orig-1", "role": "you",
                           "text": "CLAIMED words"}},
                {"id": "orig-1", "role": "you",
                 "text": "original words"},
                {"id": "orig-1", "role": "you",
                 "text": "FORGED duplicate words"},
            ])
            self.assertEqual(result["imported"], 2, result)
            self.assertEqual(
                result["duplicates"], 1, result)
            entries = self._by_id(a)
            self.assertEqual(
                entries["reply-1"].get("quote"),
                {"id": "orig-1", "role": "you",
                 "text": "original words"})
            self.assertNotIn(
                "CLAIMED", json.dumps(a.transcript()))
            self.assertNotIn(
                "FORGED", json.dumps(a.transcript()))
