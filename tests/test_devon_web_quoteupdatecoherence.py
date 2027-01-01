"""Devon web quote-update coherence (audit9).

Before: editing/deleting an entry rewrote quote snapshots on
quoting entries in the server transcript, but only the target
itself rode sync as an ``update`` past another device's cursor.
A device that had already synced the quoting reply therefore
kept rendering (and searching/exporting) the edited-out or
deleted quote words indefinitely, even though the server record
was honest. After: every quoting entry whose snapshot changed
also rides sync as an update with its own fresh seq, so both
UIs' existing apply-by-id merge honours the new quote.
"""
import json
import pathlib
import tempfile
import unittest

from nomorals.social.chat.web import WebAdapter


class QuoteUpdateCoherenceTests(unittest.TestCase):
    def _adapter(self, tmp):
        return WebAdapter(
            host="127.0.0.1", port=0, token="<redacted>",
            transcript_dir=tmp, media_dir=tmp)

    def _setup(self, a):
        target = a.record_transcript(
            "you", "old secret words")
        quote = a.resolve_quote(target["id"])
        reply = a.record_transcript(
            "you", "my reply", quote=quote)
        devon_reply = a.record_transcript(
            "devon", "devon reply", quote=quote)
        cursor = a.transcript()["latest_seq"]
        return target, reply, devon_reply, cursor

    def _updates_by_id(self, a, cursor):
        sync = a.transcript(after=cursor)
        return sync, {
            u["entry"]["id"]: u for u in sync["updates"]}

    def test_edit_update_reaches_quoting_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            target, reply, devon_reply, cursor = \
                self._setup(a)
            status, payload = a.edit_transcript_entry(
                target["id"], "new public words")
            self.assertEqual(status, 200)
            sync, by_id = self._updates_by_id(a, cursor)
            self.assertIn(target["id"], by_id)
            for quoting in (reply, devon_reply):
                self.assertIn(quoting["id"], by_id)
                entry = by_id[quoting["id"]]["entry"]
                self.assertEqual(
                    entry["quote"]["text"],
                    "new public words")
                self.assertIs(
                    entry["quote"].get("edited"), True)
                # The quoting entry keeps its own seq/order;
                # only the update carries a fresh seq.
                self.assertEqual(
                    entry["seq"], quoting["seq"])
                self.assertGreater(
                    by_id[quoting["id"]]["seq"], cursor)
            self.assertNotIn(
                "old secret", json.dumps(sync["updates"]))
            self.assertEqual(
                payload["latest_seq"], sync["latest_seq"])

    def test_delete_update_wordless_on_quoting_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            target, reply, devon_reply, cursor = \
                self._setup(a)
            status, _ = a.delete_transcript_entry(
                target["id"])
            self.assertEqual(status, 200)
            sync, by_id = self._updates_by_id(a, cursor)
            for quoting in (reply, devon_reply):
                self.assertIn(quoting["id"], by_id)
                self.assertEqual(
                    by_id[quoting["id"]]["entry"]["quote"],
                    {"id": target["id"], "deleted": True})
            self.assertNotIn(
                "old secret", json.dumps(sync["updates"]))
            raw = pathlib.Path(
                tmp, "transcript.json").read_text()
            self.assertNotIn("old secret", raw)

    def test_quoting_updates_survive_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            target, reply, devon_reply, cursor = \
                self._setup(a)
            a.edit_transcript_entry(
                target["id"], "new public words")
            again = self._adapter(tmp)
            sync, by_id = self._updates_by_id(again, cursor)
            self.assertIn(reply["id"], by_id)
            self.assertEqual(
                by_id[reply["id"]]["entry"]["quote"]["text"],
                "new public words")
            self.assertIn(devon_reply["id"], by_id)
            self.assertNotIn(
                "old secret", json.dumps(sync["updates"]))

    def test_no_spurious_quoting_updates(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            target, reply, devon_reply, cursor = \
                self._setup(a)
            # A deleted quoting entry is a wordless tombstone;
            # it must not be resurrected as a quote update.
            a.delete_transcript_entry(reply["id"])
            cursor = a.transcript()["latest_seq"]
            # Editing an unquoted entry emits only its own
            # update, exactly as before.
            other = a.record_transcript("you", "plain words")
            cursor = a.transcript()["latest_seq"]
            a.edit_transcript_entry(other["id"], "plain edited")
            sync, by_id = self._updates_by_id(a, cursor)
            self.assertEqual(set(by_id), {other["id"]})
            # Editing the target now updates only the live
            # quoting entry, not the deleted one.
            cursor = a.transcript()["latest_seq"]
            a.edit_transcript_entry(
                target["id"], "new public words")
            sync, by_id = self._updates_by_id(a, cursor)
            self.assertIn(devon_reply["id"], by_id)
            self.assertNotIn(reply["id"], by_id)


if __name__ == "__main__":
    unittest.main()
