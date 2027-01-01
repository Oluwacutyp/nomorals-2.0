"""Devon web media streaming: progressive playback, native seek.

Before: media bytes were fetched whole as a blob in both UIs (and
buffered whole in the bridge and adapter), so a large audio/video
reply downloaded fully before anything played and seeking was
impossible.

After: the adapter streams byte ranges from disk in bounded chunks,
the bridge relays the stream chunk-by-chunk (Range forwarded, 206
relayed, malformed ranges an honest 416), and both UIs register a
secret-free service worker that adds the auth header to the media
element's own range requests -- token in worker memory only, never
in a URL -- with the header-authenticated blob as fallback.
"""
import pathlib
import tempfile
import time
import types
import unittest
import urllib.error
import urllib.request

from nomorals.api.server import (
    OWNER_PRINCIPAL,
    APIServer,
    RawResponse,
)
from nomorals.social.chat.base import ChatKind, ChatRef, MediaRef
from nomorals.social.chat.web import WebAdapter

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
SW = (ROOT / "web/vercel/media-sw.js").read_text()
WEB_PY = (ROOT / "nomorals/social/chat/web.py").read_text()

CONSOLE_SECRET = "console-" + "secret"
CHAT = ChatRef(platform="web", chat_id="console", kind=ChatKind.DM)
# 200_000 deterministic bytes: several 64 KiB stream chunks.
DATA = bytes((i * 7) % 256 for i in range(200_000))


def _http(url, headers=None):
    req = urllib.request.Request(url, method="GET",
                                 headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read()


class StreamingFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.adapter = WebAdapter(host="127.0.0.1", port=0,
                                  token=CONSOLE_SECRET)
        self.assertTrue(self.adapter.start(lambda message: None))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not self.adapter.port:
            time.sleep(0.05)
        self.addCleanup(self.adapter.stop)
        self.api = APIServer(
            types.SimpleNamespace(), token="owner-" + "tok",
            console_origin=f"http://127.0.0.1:{self.adapter.port}",
            console_token=CONSOLE_SECRET)
        path = pathlib.Path(self.tmp.name) / "clip.mp4"
        path.write_bytes(DATA)
        self.adapter.send_media(
            CHAT, MediaRef(path=str(path), mime="video/mp4",
                           kind="video"), caption="clip")
        self.media_id = self.adapter.take_parts(
            "web:console")[0]["media"]["id"]
        self.url = (f"http://127.0.0.1:{self.adapter.port}"
                    f"/console/media?id={self.media_id}")
        self.hdr = {"X-Console-Token": CONSOLE_SECRET}


class AdapterStreamingTests(StreamingFixture):
    def test_full_body_streams_exact_bytes(self):
        status, headers, body = _http(self.url, self.hdr)
        self.assertEqual(status, 200)
        self.assertEqual(body, DATA)
        self.assertEqual(headers.get("Accept-Ranges"), "bytes")
        self.assertEqual(int(headers.get("Content-Length")),
                         len(DATA))

    def test_range_seek_and_suffix(self):
        status, headers, body = _http(
            self.url, {**self.hdr, "Range": "bytes=100000-100999"})
        self.assertEqual(status, 206)
        self.assertEqual(body, DATA[100000:101000])
        self.assertEqual(headers.get("Content-Range"),
                         f"bytes 100000-100999/{len(DATA)}")
        status, _h, body = _http(
            self.url, {**self.hdr, "Range": "bytes=-500"})
        self.assertEqual(status, 206)
        self.assertEqual(body, DATA[-500:])
        status, _h, body = _http(
            self.url, {**self.hdr, "Range": "bytes=0-0"})
        self.assertEqual((status, body), (206, DATA[:1]))

    def test_malformed_and_unsatisfiable_ranges_are_416(self):
        for bad in ("bytes=0-1,5-9", "bytes=-0", "bytes=-",
                    "items=0-1", f"bytes={len(DATA)}-",
                    "bytes=50-10"):
            status, headers, body = _http(
                self.url, {**self.hdr, "Range": bad})
            self.assertEqual(status, 416, bad)
            self.assertEqual(headers.get("Content-Range"),
                             f"bytes */{len(DATA)}", bad)
            self.assertEqual(body, b"", bad)

    def test_media_stream_handle_and_bytes_compat(self):
        found = self.adapter.media_stream(self.media_id)
        self.assertIsNotNone(found)
        handle, total, mime, name, kind = found
        try:
            self.assertEqual((total, mime, kind),
                             (len(DATA), "video/mp4", "video"))
            handle.seek(10)
            self.assertEqual(handle.read(5), DATA[10:15])
        finally:
            handle.close()
        body, mime, _name, _kind = self.adapter.media_bytes(
            self.media_id)
        self.assertEqual(body, DATA)

    def test_worker_script_secret_free_and_page_csp(self):
        base = f"http://127.0.0.1:{self.adapter.port}"
        status, headers, body = _http(base + "/console/media-sw.js")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Service-Worker-Allowed"), "/")
        text = body.decode()
        self.assertIn("devon-console-media-token", text)
        self.assertIn("X-Console-Token", text)
        self.assertNotIn(CONSOLE_SECRET, text)
        self.assertNotIn(self.tmp.name, text)
        status, headers, _body = _http(base + "/console")
        self.assertEqual(status, 200)
        csp = headers.get("Content-Security-Policy", "")
        self.assertIn("worker-src 'self'", csp)
        self.assertIn("media-src blob: 'self'", csp)


class BridgeStreamingTests(StreamingFixture):
    def _dispatch(self, headers=None):
        return self.api.dispatch(
            "GET", "/console/media", {}, {"id": self.media_id},
            principal=OWNER_PRINCIPAL, headers=headers or {})

    def test_bridge_streams_chunks_not_buffered_body(self):
        status, payload = self._dispatch()
        self.assertEqual(status, 200, payload)
        self.assertIsInstance(payload, RawResponse)
        self.assertIsNotNone(payload.stream)
        self.assertEqual(payload.content_length, len(DATA))
        chunks = list(payload.iter_chunks())
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(c) <= 65536 for c in chunks))
        self.assertEqual(b"".join(chunks), DATA)
        self.assertNotIn(CONSOLE_SECRET, str(payload.headers))
        self.assertNotIn(self.tmp.name, str(payload.headers))

    def test_bridge_forwards_range_and_relays_206(self):
        status, payload = self._dispatch(
            {"Range": "bytes=150000-150099"})
        self.assertEqual(status, 206, payload)
        self.assertEqual(payload.headers.get("Content-Range"),
                         f"bytes 150000-150099/{len(DATA)}")
        self.assertEqual(payload.content_length, 100)
        self.assertEqual(b"".join(payload.iter_chunks()),
                         DATA[150000:150100])

    def test_bridge_malformed_range_416_and_expired_410(self):
        status, payload = self._dispatch({"Range": "bytes=0-1,5-9"})
        self.assertEqual((status, payload.get("code")),
                         (416, "media_range_invalid"))
        status, payload = self._dispatch(
            {"Range": f"bytes={len(DATA) + 1}-"})
        self.assertEqual((status, payload.get("code")),
                         (416, "media_range_invalid"))
        self.adapter._media[self.media_id]["expires"] = (
            time.time() - 1)
        status, payload = self._dispatch({"Range": "bytes=0-0"})
        self.assertEqual((status, payload.get("code")),
                         (410, "media_unavailable"))

    def test_raw_response_body_materialises_for_small_callers(self):
        payload = RawResponse(stream=iter([b"ab", b"cd"]),
                              content_length=4)
        self.assertEqual(payload.body, b"abcd")
        self.assertEqual(list(payload.iter_chunks()), [b"abcd"])


class StreamingUiWiringTests(unittest.TestCase):
    def test_vercel_worker_adds_header_forwards_range(self):
        self.assertIn('"/api/console/media"', SW)
        self.assertIn('"Authorization", "Bearer " + ownerToken', SW)
        self.assertIn("devon-media-token", SW)
        # Range rides through untouched: the worker never sets it.
        self.assertNotIn('headers.set("Range"', SW)
        self.assertNotIn("localStorage", SW)

    def test_vercel_ui_probes_then_streams_with_blob_fallback(self):
        self.assertIn("ensureMediaWorker", JS)
        self.assertIn('register("/media-sw.js"', JS)
        self.assertIn("probeMedia", JS)
        self.assertIn('"Range": "bytes=0-0"', JS)
        self.assertIn("streamUrl", JS)
        self.assertIn('apiBlob("/console/media?id="', JS)
        self.assertNotIn("&token", JS.split("chatAddMedia")[1][:2000])

    def test_console_page_worker_wiring(self):
        self.assertIn("/console/media-sw.js", WEB_PY)
        self.assertIn("ensureMediaWorker", WEB_PY)
        self.assertIn("devon-console-media-token", WEB_PY)
        self.assertIn("postMediaToken", WEB_PY)
        self.assertIn('probeHeaders["Range"]="bytes=0-0"', WEB_PY)
        self.assertIn("streamUrl", WEB_PY)


if __name__ == "__main__":
    unittest.main()
