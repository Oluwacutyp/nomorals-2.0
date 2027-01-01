"""Devon web parts coherence (audit11).

Before: clearing the transcript everywhere (or trimming past
the retained window) removed Devon replies from every record,
but the per-session reply-parts log kept its own copy — a tab
that had registered before the reply and not yet polled (or a
legacy no-session drain) still received the cleared/trimmed
words and media descriptor, resurrecting them locally. After:
parts whose entry is cleared/trimmed purge from the log;
clear advances session cursors so no false "expired" notice
fires, trim counts purged parts as dropped honestly, new
parts after a clear still arrive, and non-owner chat parts
are untouched.
"""
import tempfile
import unittest
from unittest import mock

from nomorals.social.chat import web as web_mod
from nomorals.social.chat.base import ChatKind, ChatRef
from nomorals.social.chat.web import WebAdapter

KEY = "web:console"


class PartsCoherenceTests(unittest.TestCase):
    def _adapter(self, tmp=""):
        return WebAdapter(
            host="127.0.0.1", port=0, token="tok",
            transcript_dir=tmp, media_dir=tmp)

    def setUp(self):
        self.adapter = self._adapter()
        self.chat = ChatRef(platform="web", chat_id="console",
                            kind=ChatKind.DM)

    def test_clear_purges_registered_and_legacy_parts(self):
        a = self.adapter
        a.note_session(KEY, "tab-a")
        a.send(self.chat, "secret reply")
        a.clear_transcript()
        parts, dropped = a.drain_parts(KEY, "tab-a")
        self.assertEqual(parts, [])
        self.assertEqual(dropped, 0)
        self.assertEqual(a.take_parts(KEY), [])
        self.assertEqual(a.pending_parts(KEY), [])

    def test_new_part_after_clear_still_arrives(self):
        a = self.adapter
        a.note_session(KEY, "tab-a")
        a.send(self.chat, "cleared reply")
        a.clear_transcript()
        a.send(self.chat, "fresh reply")
        self.assertEqual(a.take_parts(KEY, "tab-a"),
                         ["fresh reply"])
        self.assertEqual(a.take_parts(KEY), ["fresh reply"])

    def test_trim_purges_trimmed_part_counts_dropped(self):
        a = self.adapter
        a.note_session(KEY, "slow-tab")
        with mock.patch.object(
                web_mod, "_TRANSCRIPT_MAX_ENTRIES", 2):
            a.send(self.chat, "aged reply")
            a.send(self.chat, "kept one")
            a.send(self.chat, "kept two")
        parts, dropped = a.drain_parts(KEY, "slow-tab")
        self.assertEqual(parts, ["kept one", "kept two"])
        self.assertEqual(dropped, 1)

    def test_clear_purges_media_part_descriptor(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            a.note_session(KEY, "tab-a")
            descriptor, _path = a.register_upload(
                b"\xff\xd8\xffsecret-photo-bytes",
                name="cat.jpg", mime="image/jpeg",
                kind="image", caption="secret caption")
            a._append_part(self.chat, {
                "kind": "media", "media": descriptor})
            a.clear_transcript()
            self.assertEqual(a.take_parts(KEY, "tab-a"), [])
            self.assertEqual(a.take_parts(KEY), [])

    def test_non_owner_parts_untouched_by_clear(self):
        a = self.adapter
        other = ChatRef(platform="web", chat_id="other",
                        kind=ChatKind.DM)
        a.send(other, "other chat reply")
        a.send(self.chat, "owner reply")
        a.clear_transcript()
        self.assertEqual(a.take_parts(other.key),
                         ["other chat reply"])
        self.assertEqual(a.take_parts(KEY), [])


if __name__ == "__main__":
    unittest.main()
