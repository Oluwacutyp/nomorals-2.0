"""Stored share/blob MIME cannot inject a response header.

Before: a share record accepted any non-empty mime
string and /share/ sent it raw as Content-Type, so
a corrupt or crafted stored mime carrying CRLF
injected extra response headers (or crashed the
handler on non-Latin-1); BlobStore put_* likewise
stored a caller-supplied mime verbatim, which then
rode into share records. After: an invalid mime
falls back to the filename/extension guess (or
octet-stream) at blob put, share record load, and
the /share/ response; ordinary mimes survive.
"""
import http.server
import json
import pathlib
import tempfile
import threading
import types
import unittest
import urllib.request

from nomorals.api.server import APIServer, _make_handler
from nomorals.storage.share import ShareStore, mint_share

EVIL = "text/plain\r\nInjected: 1"


class ShareMimeTests(unittest.TestCase):
    def test_share_stored_mime_cannot_inject(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = pathlib.Path(tmp.name)
        source = home / "notes.txt"
        source.write_bytes(b"shared-bytes")
        context = types.SimpleNamespace(
            settings=types.SimpleNamespace(home=str(home)))
        api = APIServer(context, token="t",
                        console_origin="", console_token="")
        httpd = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), _make_handler(api))
        thread = threading.Thread(
            target=httpd.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(httpd.shutdown)
        base = "http://127.0.0.1:%d" % httpd.server_address[1]
        for evil in (EVIL, "text/plain; charset=x\r\nInjected: 2",
                     "\uc0ac\uc9c4/png", "not a mime"):
            minted = mint_share(
                ShareStore(str(home)), str(source),
                filename="notes.txt", downloads=1)
            self.assertTrue(minted["ok"], minted)
            store_file = home / "data" / "shares.json"
            data = json.loads(store_file.read_text())
            for row in data["shares"].values():
                row["mime"] = evil
            store_file.write_text(json.dumps(data))
            with urllib.request.urlopen(
                    base + minted["link"], timeout=5) as resp:
                self.assertEqual(resp.read(), b"shared-bytes")
                self.assertIsNone(resp.headers.get("Injected"))
                self.assertEqual(
                    resp.headers["Content-Type"], "text/plain")

    def test_blob_put_mime_validated(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = pathlib.Path(tmp.name)
        store = ShareStore(str(home)).blob_store()
        info = store.put_bytes(b"hello", mime=EVIL)
        self.assertNotIn("\r", info.mime)
        self.assertNotIn("Injected", info.mime)
        src = home / "song.mp3"
        src.write_bytes(b"mp3-bytes")
        info = store.put_file(src, mime="audio/mpeg\r\nInjected: 3")
        self.assertEqual(info.mime, "audio/mpeg")
        info = store.put_bytes(b"world!", mime="application/json")
        self.assertEqual(info.mime, "application/json")


if __name__ == "__main__":
    unittest.main()
