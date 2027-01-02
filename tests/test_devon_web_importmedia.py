"""Devon web import media-descriptor claim (consol41).

Before: an imported entry could claim the attachment
descriptor id of a live photo belonging to another retained
entry (or of an upload still in flight), attaching the
server-held bytes to forged history under a forged caption;
deleting the original entry then kept the photo fetchable
through the imported copy, defeating delete-drops-bytes.
After: import strips descriptors whose id is live in the
media registry or already referenced by a retained entry;
an unknown legacy descriptor (bytes long gone) still
imports and renders unavailable honestly.
"""
import tempfile
import unittest

from nomorals.social.chat.web import WebAdapter


class ImportMediaClaimTests(unittest.TestCase):
    def _adapter(self, tmp):
        return WebAdapter(
            host="127.0.0.1", port=0, token="x",
            transcript_dir=tmp, media_dir=tmp)

    def _by_id(self, a):
        return {e["id"]: e
                for e in a.transcript()["entries"]}

    def _claim(self, entry_id, media_id, caption="forged"):
        return {"id": entry_id, "role": "devon",
                "text": "look at this",
                "attachments": [{
                    "id": media_id, "kind": "image",
                    "name": "cat.jpg", "caption": caption,
                    "mime": "image/jpeg"}]}

    def test_claimed_live_descriptor_stripped_delete_drops(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            descriptor, _path = a.register_upload(
                b"\xff\xd8\xffsecret-photo-bytes",
                name="cat.jpg", mime="image/jpeg",
                kind="image", caption="secret caption")
            entry = a.record_transcript(
                "you", "secret caption", media=[descriptor])
            result = a.import_transcript(
                [self._claim("forged-1", descriptor["id"])])
            self.assertEqual(result["imported"], 1, result)
            forged = self._by_id(a)["forged-1"]
            self.assertNotIn("attachments", forged)
            self.assertNotIn("media", forged)
            a.delete_transcript_entry(entry["id"])
            self.assertIsNone(
                a.media_bytes(descriptor["id"]))

    def test_inflight_claim_stripped_unknown_legacy_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            descriptor, _path = a.register_upload(
                b"\xff\xd8\xffinflight-photo",
                name="dog.jpg", mime="image/jpeg",
                kind="image", caption="inflight caption")
            result = a.import_transcript([
                self._claim("forged-2", descriptor["id"]),
                self._claim("legacy-1", "m-legacyunknown1",
                            caption="old caption"),
            ])
            self.assertEqual(result["imported"], 2, result)
            entries = self._by_id(a)
            self.assertNotIn(
                "attachments", entries["forged-2"])
            self.assertEqual(
                [d["id"] for d in
                 entries["legacy-1"]["attachments"]],
                ["m-legacyunknown1"])
            self.assertIsNotNone(
                a.media_bytes(descriptor["id"]))

    def test_mixed_attachments_and_restart_clean(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            descriptor, _path = a.register_upload(
                b"\xff\xd8\xffsecret-photo-bytes",
                name="cat.jpg", mime="image/jpeg",
                kind="image", caption="secret caption")
            a.record_transcript(
                "you", "secret caption", media=[descriptor])
            mixed = self._claim("forged-3", descriptor["id"])
            mixed["attachments"].append({
                "id": "m-legacyunknown2", "kind": "image",
                "name": "old.jpg", "caption": "old",
                "mime": "image/jpeg"})
            result = a.import_transcript([mixed])
            self.assertEqual(result["imported"], 1, result)
            for adapter in (a, self._adapter(tmp)):
                forged = self._by_id(adapter)["forged-3"]
                self.assertEqual(
                    [d["id"] for d in forged["attachments"]],
                    ["m-legacyunknown2"])
                self.assertEqual(
                    forged["media"]["id"],
                    "m-legacyunknown2")


if __name__ == "__main__":
    unittest.main()
