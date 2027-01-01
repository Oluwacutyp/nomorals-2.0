"""Devon web media persistence: registry survives a bot restart.

Before: the web-console media registry was in-process only, so a
bot restart expired every outstanding media id to an honest 410
even inside the 1 h TTL — transcript media died on every restart.

After: with a media store directory (wired by the adapter factory
to ``<home>/data/media/web-console``), send_media copies the bytes
under the opaque id with an atomic index (no original path, no
credential on disk); a fresh adapter over the same directory serves
the same id; expired/orphan/corrupt entries sweep honestly; total
store bytes are capped oldest-first; an unwritable store degrades
to in-process serving named in health.
"""
import json
import os
import pathlib
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

from nomorals.social.chat import web as web_mod
from nomorals.social.chat.base import ChatKind, ChatRef, MediaRef
from nomorals.social.chat.web import WebAdapter

ROOT = pathlib.Path(__file__).resolve().parents[1]
CHAT = ChatRef(platform="web", chat_id="console", kind=ChatKind.DM)
PNG = b"\x89PNG\r\n\x1a\n" + b"fake-png-bytes" * 8
SECRET = "console-" + "secret-value"


class PersistTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = str(pathlib.Path(self.tmp.name) / "store")

    def _adapter(self, **kw):
        return WebAdapter(host="127.0.0.1", port=0, token=SECRET,
                          media_dir=self.store, **kw)

    def _send(self, adapter, name="photo.png", data=PNG):
        src = pathlib.Path(self.tmp.name) / name
        src.write_bytes(data)
        result = adapter.send_media(
            CHAT, MediaRef(path=str(src), mime="image/png",
                           kind="image"), caption="look")
        self.assertTrue(result.ok)
        part = adapter.take_parts("web:console")[-1]
        return part["media"]["id"], src

    def test_media_survives_restart_and_original_deletion(self):
        adapter = self._adapter()
        media_id, src = self._send(adapter)
        src.unlink()  # original gone; stored copy must serve
        restarted = self._adapter()  # fresh process shape
        found = restarted.media_bytes(media_id)
        self.assertIsNotNone(found)
        body, mime, name, kind = found
        self.assertEqual(body, PNG)
        self.assertEqual((mime, name, kind),
                         ("image/png", "photo.png", "image"))
        self.assertEqual(restarted.health()["media_store"],
                         "persisted")

    def test_index_carries_no_path_or_credential(self):
        adapter = self._adapter()
        media_id, src = self._send(adapter)
        index = (pathlib.Path(self.store) / "index.json").read_text()
        self.assertNotIn(str(src), index)
        self.assertNotIn(self.tmp.name, index)
        self.assertNotIn(SECRET, index)
        parsed = json.loads(index)
        self.assertEqual(list(parsed["items"]), [media_id])
        entry = parsed["items"][media_id]
        self.assertEqual(
            sorted(entry),
            ["expires", "kind", "mime", "name", "seen", "size"])
        mode = os.stat(pathlib.Path(self.store)
                       / f"{media_id}.bin").st_mode & 0o777
        self.assertEqual(mode, 0o600)

    def test_expired_entry_swept_on_load(self):
        adapter = self._adapter()
        media_id, _src = self._send(adapter)
        index_path = pathlib.Path(self.store) / "index.json"
        parsed = json.loads(index_path.read_text())
        parsed["items"][media_id]["expires"] = time.time() - 10
        index_path.write_text(json.dumps(parsed))
        restarted = self._adapter()
        self.assertIsNone(restarted.media_bytes(media_id))
        self.assertFalse((pathlib.Path(self.store)
                          / f"{media_id}.bin").exists())
        self.assertEqual(json.loads(index_path.read_text())["items"],
                         {})

    def test_corrupt_index_degrades_and_send_still_works(self):
        pathlib.Path(self.store).mkdir(parents=True)
        (pathlib.Path(self.store) / "index.json").write_bytes(
            b"{not json!!")
        adapter = self._adapter()
        self.assertEqual(adapter.health()["media_store"], "degraded")
        quarantined = list(pathlib.Path(self.store).glob(
            "index.json.corrupt-*"))
        self.assertEqual(len(quarantined), 1)
        media_id, _src = self._send(adapter)
        self.assertIsNotNone(adapter.media_bytes(media_id))
        restarted = self._adapter()
        self.assertIsNotNone(restarted.media_bytes(media_id))

    def test_hostile_index_entries_dropped(self):
        pathlib.Path(self.store).mkdir(parents=True)
        now = time.time()
        good_id = "a" * 32
        (pathlib.Path(self.store) / f"{good_id}.bin").write_bytes(PNG)
        items = {
            good_id: {"mime": "text/html", "kind": "image",
                      "name": "../../etc/passwd", "size": len(PNG),
                      "expires": now + 600, "seen": now},
            "../escape": {"mime": "image/png", "kind": "image",
                          "name": "x.png", "size": 1,
                          "expires": now + 600, "seen": now},
            "b" * 32: {"mime": "image/png", "kind": "image",
                       "name": "y.png", "size": "huge",
                       "expires": now + 600, "seen": now},
            "c" * 32: {"mime": "image/png", "kind": "image",
                       "name": "z.png", "size": 999,
                       "expires": now + 600, "seen": now},
        }
        (pathlib.Path(self.store) / "index.json").write_text(
            json.dumps({"version": 1, "items": items}))
        adapter = self._adapter()
        found = adapter.media_bytes(good_id)
        self.assertIsNotNone(found)
        _body, mime, name, _kind = found
        self.assertEqual(mime, "application/octet-stream")
        self.assertEqual(name, "passwd")
        self.assertIsNone(adapter.media_bytes("b" * 32))
        self.assertIsNone(adapter.media_bytes("c" * 32))

    def test_orphan_bytes_swept_on_load(self):
        pathlib.Path(self.store).mkdir(parents=True)
        orphan = pathlib.Path(self.store) / ("d" * 32 + ".bin")
        orphan.write_bytes(b"orphan")
        tmp = pathlib.Path(self.store) / "index.json.tmp-1-abc"
        tmp.write_bytes(b"partial")
        self._adapter()
        self.assertFalse(orphan.exists())
        self.assertFalse(tmp.exists())

    def test_store_byte_cap_evicts_oldest(self):
        adapter = self._adapter()
        with mock.patch.object(web_mod, "_MEDIA_STORE_MAX_BYTES",
                               len(PNG) * 2):
            ids = [self._send(adapter, name=f"p{i}.png")[0]
                   for i in range(3)]
        self.assertIsNone(adapter.media_bytes(ids[0]))
        self.assertIsNotNone(adapter.media_bytes(ids[1]))
        self.assertIsNotNone(adapter.media_bytes(ids[2]))
        self.assertFalse((pathlib.Path(self.store)
                          / f"{ids[0]}.bin").exists())
        restarted = self._adapter()
        self.assertIsNone(restarted.media_bytes(ids[0]))
        self.assertIsNotNone(restarted.media_bytes(ids[2]))

    def test_item_cap_eviction_deletes_stored_bytes(self):
        adapter = self._adapter()
        with mock.patch.object(web_mod, "_MAX_MEDIA_ITEMS", 2):
            ids = [self._send(adapter, name=f"q{i}.png")[0]
                   for i in range(3)]
        self.assertIsNone(adapter.media_bytes(ids[0]))
        self.assertFalse((pathlib.Path(self.store)
                          / f"{ids[0]}.bin").exists())

    def test_unwritable_store_degrades_to_memory(self):
        blocker = pathlib.Path(self.tmp.name) / "a-file"
        blocker.write_bytes(b"x")
        adapter = WebAdapter(host="127.0.0.1", port=0, token=SECRET,
                             media_dir=str(blocker / "store"))
        media_id, _src = self._send(adapter)
        self.assertIsNotNone(adapter.media_bytes(media_id))
        self.assertEqual(adapter.health()["media_store"], "degraded")

    def test_memory_only_without_store_dir(self):
        adapter = WebAdapter(host="127.0.0.1", port=0, token=SECRET)
        src = pathlib.Path(self.tmp.name) / "photo.png"
        src.write_bytes(PNG)
        adapter.send_media(
            CHAT, MediaRef(path=str(src), mime="image/png",
                           kind="image"))
        media_id = adapter.take_parts(
            "web:console")[-1]["media"]["id"]
        self.assertEqual(adapter.health()["media_store"],
                         "memory-only")
        restarted = WebAdapter(host="127.0.0.1", port=0,
                               token=SECRET)
        self.assertIsNone(restarted.media_bytes(media_id))

    def test_factory_wires_store_under_data_home(self):
        source = (ROOT / "nomorals/social/chat/__init__.py"
                  ).read_text()
        self.assertIn('settings.resolve(\n                '
                      '"data/media/web-console")', source)

    def test_http_serve_after_restart_header_only(self):
        adapter = self._adapter()
        media_id, _src = self._send(adapter)
        restarted = self._adapter()
        thread = threading.Thread(
            target=restarted.run, args=(lambda msg: None,),
            daemon=True)
        thread.start()
        self.addCleanup(restarted.stop)
        for _ in range(100):
            if restarted.port:
                break
            time.sleep(0.02)
        url = (f"http://127.0.0.1:{restarted.port}"
               f"/console/media?id={media_id}")
        req = urllib.request.Request(
            url, headers={"X-Console-Token": SECRET})
        with urllib.request.urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.read(), PNG)
        req = urllib.request.Request(url + "&token=" + SECRET)
        try:
            urllib.request.urlopen(req, timeout=5)
            self.fail("query token must be refused")
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, 403)
            self.assertIn(b"token_in_query", exc.read())


if __name__ == "__main__":
    unittest.main()
