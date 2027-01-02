"""Devon web load-time copy coherence (consol39).

Before: edit/delete rewrote every copy in-process (retained
quote snapshots, earlier update copies, pending/delivered
copies), and load rebuilt the pending/delivered copies — but
a persisted store whose update copies or retained-entry quote
copies were stale (pre-duplicated store, older writer) served
them verbatim after reload: sync updates resurrected
edited-out and deleted words, and a retained reply kept
quoting words its retained target no longer held. The stale
words also stayed in the store.
After: load rebuilds retained-entry quote copies whose target
is retained and every update copy from the retained entry,
and persists the cleaned store. A quote whose target aged
out keeps its history snapshot untouched.
"""
import json
import tempfile
import time
import unittest
from unittest import mock

from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import WebAdapter


class LoadCopiesTests(unittest.TestCase):
    def _adapter(self, tmp):
        return WebAdapter(
            host="127.0.0.1", port=0, token="x",
            transcript_dir=tmp, media_dir=tmp)

    def _tamper(self, a, fn):
        path = a._transcript_path()
        with open(path) as handle:
            data = json.load(handle)
        fn(data)
        with open(path, "w") as handle:
            json.dump(data, handle)
        return path

    def test_stale_update_copies_rebuilt_on_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            e = a.record_transcript(
                "you", "secret original words")
            a.edit_transcript_entry(
                e["id"], "public edited words")
            path = self._tamper(a, lambda d: d["updates"][0]
                                ["entry"].update(
                                    text="secret original words"))
            b = self._adapter(tmp)
            sync = b.transcript(after=0)
            self.assertEqual(
                [u["entry"]["text"]
                 for u in sync["updates"]],
                ["public edited words"], sync["updates"])
            self.assertNotIn(
                "secret original", json.dumps(sync))
            with open(path) as handle:
                self.assertNotIn(
                    "secret original", handle.read())

    def test_deleted_words_not_resurrected_by_update(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            e = a.record_transcript(
                "you", "deleted secret words")
            a.delete_transcript_entry(e["id"])

            def forge(d):
                d["updates"][0]["entry"] = {
                    "id": e["id"], "role": "you",
                    "text": "deleted secret words",
                    "seq": e["seq"], "ts": time.time()}
            path = self._tamper(a, forge)
            b = self._adapter(tmp)
            sync = b.transcript(after=0)
            self.assertNotIn(
                "deleted secret", json.dumps(sync))
            self.assertTrue(
                sync["updates"][0]["entry"].get("deleted"),
                sync["updates"])
            with open(path) as handle:
                self.assertNotIn(
                    "deleted secret", handle.read())

    def test_retained_quote_rebuilt_aged_out_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            t = a.record_transcript(
                "you", "quote secret original")
            q = a.resolve_quote(t["id"])
            r = a.record_transcript(
                "devon", "reply words", quote=q)
            a.delete_transcript_entry(t["id"])

            def forge(d):
                for entry in d["entries"]:
                    if entry["id"] == r["id"]:
                        entry["quote"] = {
                            "id": t["id"], "role": "you",
                            "text": "quote secret original"}
                for update in d["updates"]:
                    if update["entry"]["id"] == r["id"]:
                        update["entry"]["quote"] = {
                            "id": t["id"], "role": "you",
                            "text": "quote secret original"}
            path = self._tamper(a, forge)
            b = self._adapter(tmp)
            sync = b.transcript(after=0)
            self.assertNotIn(
                "quote secret", json.dumps(sync))
            reply = [e for e in sync["entries"]
                     if e["id"] == r["id"]][0]
            self.assertEqual(
                reply["quote"],
                {"id": t["id"], "deleted": True}, reply)
            with open(path) as handle:
                self.assertNotIn(
                    "quote secret", handle.read())
            # Aged-out target: history snapshot stands.
            with mock.patch.object(
                    web_mod, "_TRANSCRIPT_MAX_ENTRIES", 1):
                b.record_transcript("devon", "filler")
            c = self._adapter(tmp)
            entries = c.transcript()["entries"]
            self.assertEqual(
                [e["text"] for e in entries], ["filler"])
