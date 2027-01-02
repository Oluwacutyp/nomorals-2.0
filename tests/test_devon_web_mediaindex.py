"""Devon web media index: corrupt expiry tails never fetch.

The persisted media index re-validated id/mime/kind/name/size
against the stored bytes, but read expires/seen/size through
raw int()/float() coercion: an Infinity, NaN, numeric-string
or far-future expires loaded as a live entry (now > expires
is False for Infinity/NaN), so the photo stayed fetchable
past the 1 h TTL forever and the index re-persisted the
Infinity/NaN literals as invalid JSON. A corrupt seen
poisoned oldest-first eviction the same way, and a string/
float/bool size was coerced into a match.

After: size is a real int, expires/seen are real finite
numbers inside one TTL window (plus a small sibling clock
skew), no coercion; anything else drops with its bytes,
exactly like an expired entry. A good entry inside the
window still loads and serves.
"""
import json
import pathlib
import tempfile
import time
import unittest

from nomorals.social.chat.web import WebAdapter

PNG = b"\x89PNG\r\n\x1a\n" + b"fake-png-bytes" * 8


class MediaIndexTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = pathlib.Path(self.tmp.name) / "store"
        self.store.mkdir(parents=True)
        self.now = time.time()

    def _load(self, cases):
        items = {}
        for media_id, over in cases.items():
            body = over.pop("body", PNG)
            (self.store / f"{media_id}.bin").write_bytes(body)
            items[media_id] = {
                "mime": "image/png", "kind": "image",
                "name": "x.png", "size": len(body),
                "expires": self.now + 600, "seen": self.now,
                **over}
        (self.store / "index.json").write_text(
            json.dumps({"version": 1, "items": items}))
        return WebAdapter(host="127.0.0.1", port=0, token="t",
                          media_dir=str(self.store))

    def _assert_dropped(self, adapter, media_id):
        self.assertIsNone(adapter.media_bytes(media_id))
        self.assertFalse(
            (self.store / f"{media_id}.bin").exists())
        index = (self.store / "index.json").read_text()
        self.assertNotIn(media_id, json.loads(index)["items"])
        self.assertNotIn("Infinity", index)
        self.assertNotIn("NaN", index)

    def test_corrupt_expires_tails_dropped(self):
        cases = {
            "a" * 32: {"expires": float("inf")},
            "b" * 32: {"expires": float("nan")},
            "c" * 32: {"expires": str(self.now + 600)},
            "d" * 32: {"expires": self.now + 86400 * 365},
            "e" * 32: {"expires": True},
            "f" * 32: {"expires": self.now + 600},
        }
        adapter = self._load(cases)
        for media_id in list(cases)[:-1]:
            self._assert_dropped(adapter, media_id)
        found = adapter.media_bytes("f" * 32)
        self.assertIsNotNone(found)
        self.assertEqual(found[0], PNG)

    def test_corrupt_seen_and_size_dropped(self):
        cases = {
            "a" * 32: {"seen": float("inf")},
            "b" * 32: {"seen": float("nan")},
            "c" * 32: {"seen": str(self.now)},
            "d" * 32: {"seen": self.now + 86400 * 365},
            "e" * 32: {"size": str(len(PNG))},
            "f" * 32: {"size": len(PNG) + 0.9},
            "g" * 32: {"size": True, "body": b"x"},
            "h" * 32: {},
        }
        adapter = self._load(cases)
        for media_id in list(cases)[:-1]:
            self._assert_dropped(adapter, media_id)
        self.assertIsNotNone(adapter.media_bytes("h" * 32))

    def test_ttl_window_edges_kept(self):
        cases = {
            "a" * 32: {"expires": self.now + 3590,
                       "seen": self.now - 10},
            "b" * 32: {"expires": self.now - 10},
        }
        adapter = self._load(cases)
        self.assertIsNotNone(adapter.media_bytes("a" * 32))
        self._assert_dropped(adapter, "b" * 32)


if __name__ == "__main__":
    unittest.main()
