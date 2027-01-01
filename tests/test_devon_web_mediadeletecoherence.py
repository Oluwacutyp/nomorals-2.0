"""Devon web media-delete coherence (audit10).

Before: deleting a media message, clearing the transcript
everywhere, or trimming past the retained window removed the
descriptor from every record, but the bytes stayed in the media
registry (and the persisted store) fetchable by id until the
TTL — a deleted photo still downloaded on any device that had
seen its descriptor. After: media whose last retained entry is
deleted/cleared/trimmed is dropped with its stored bytes; a
descriptor still referenced by a retained entry stays fetchable.
"""
import pathlib
import tempfile
import unittest
from unittest import mock

from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import WebAdapter


class MediaDeleteCoherenceTests(unittest.TestCase):
    def _adapter(self, tmp):
        return WebAdapter(
            host="127.0.0.1", port=0, token="<redacted>",
            transcript_dir=tmp, media_dir=tmp)

    def _media_entry(self, a, role="you"):
        descriptor, _path = a.register_upload(
            b"\xff\xd8\xffsecret-photo-bytes",
            name="cat.jpg", mime="image/jpeg", kind="image",
            caption="secret caption")
        entry = a.record_transcript(
            role, "secret caption", media=[descriptor])
        return descriptor, entry

    def test_delete_drops_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            descriptor, entry = self._media_entry(a)
            self.assertIsNotNone(
                a.media_bytes(descriptor["id"]))
            a.delete_transcript_entry(entry["id"])
            self.assertIsNone(a.media_bytes(descriptor["id"]))
            self.assertFalse(pathlib.Path(
                tmp, descriptor["id"] + ".bin").exists())
            index = pathlib.Path(tmp, "index.json")
            if index.exists():
                self.assertNotIn(
                    descriptor["id"], index.read_text())

    def test_shared_descriptor_survives_until_last_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            descriptor, first = self._media_entry(a)
            second = a.record_transcript(
                "you", "secret caption", media=[descriptor])
            a.delete_transcript_entry(first["id"])
            self.assertIsNotNone(
                a.media_bytes(descriptor["id"]))
            a.delete_transcript_entry(second["id"])
            self.assertIsNone(a.media_bytes(descriptor["id"]))

    def test_clear_drops_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            own, _entry = self._media_entry(a)
            devon, _entry2 = self._media_entry(a, role="devon")
            a.clear_transcript()
            self.assertIsNone(a.media_bytes(own["id"]))
            self.assertIsNone(a.media_bytes(devon["id"]))
            self.assertFalse(pathlib.Path(
                tmp, own["id"] + ".bin").exists())
            self.assertFalse(pathlib.Path(
                tmp, devon["id"] + ".bin").exists())

    def test_trim_drops_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            with mock.patch.object(
                    web_mod, "_TRANSCRIPT_MAX_ENTRIES", 3):
                descriptor, _entry = self._media_entry(a)
                for i in range(3):
                    a.record_transcript("you", f"filler {i}")
                self.assertIsNone(
                    a.media_bytes(descriptor["id"]))
                self.assertFalse(pathlib.Path(
                    tmp, descriptor["id"] + ".bin").exists())

    def test_load_trim_drops_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            descriptor, _entry = self._media_entry(a)
            for i in range(3):
                a.record_transcript("you", f"filler {i}")
            # Restart with a smaller retained window: the load
            # trim ages the media entry out before the media
            # store loads, and its bytes must not resurrect.
            with mock.patch.object(
                    web_mod, "_TRANSCRIPT_MAX_ENTRIES", 3):
                again = self._adapter(tmp)
            self.assertIsNone(again.media_bytes(descriptor["id"]))
            self.assertFalse(pathlib.Path(
                tmp, descriptor["id"] + ".bin").exists())


if __name__ == "__main__":
    unittest.main()
