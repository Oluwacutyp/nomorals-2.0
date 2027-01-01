"""Devon web media: media replies render for real, not "[media]".

Before: WebAdapter.send_media captured a bare "[media] — caption"
text line; the browser never saw the image/audio/video/file.

After: send_media captures a structured part (opaque id, kind, mime,
name, size, caption — never the server path); bytes serve from
GET /console/media on the adapter and through the owner-only API
bridge as a header-authenticated blob (no credential in any URL);
images inline, audio/video playable, documents download; bounded
registry; expired/vanished/oversized/view-once is an honest
unavailable note; per-session parts semantics preserved.
"""
import json
import pathlib
import tempfile
import time
import types
import unittest
import urllib.error
import urllib.request

from nomorals.api.server import (
    DEFAULT_PRINCIPAL,
    OWNER_PRINCIPAL,
    APIServer,
    RawResponse,
)
from nomorals.social.chat import web as web_mod
from nomorals.social.chat.base import ChatKind, ChatRef, MediaRef
from nomorals.social.chat.web import WebAdapter

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CSS = (ROOT / "web/vercel/styles.css").read_text()

OWNER = "owner-" + "tok"
CONSOLE_SECRET = "console-" + "secret-value"
CHAT = ChatRef(platform="web", chat_id="console", kind=ChatKind.DM)
PNG = b"\x89PNG\r\n\x1a\n" + b"fake-png-bytes" * 8


def _http(method, url, headers=None):
    req = urllib.request.Request(url, method=method,
                                 headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read()


class MediaCaptureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.adapter = WebAdapter(host="127.0.0.1", port=0,
                                  token=CONSOLE_SECRET)

    def _file(self, name, data):
        path = pathlib.Path(self.tmp.name) / name
        path.write_bytes(data)
        return str(path)

    def test_image_part_is_structured_and_path_free(self):
        path = self._file("photo.png", PNG)
        result = self.adapter.send_media(
            CHAT, MediaRef(path=path, mime="image/png", kind="image"),
            caption="look")
        self.assertTrue(result.ok)
        parts = self.adapter.take_parts("web:console")
        self.assertEqual(len(parts), 1)
        part = parts[0]
        self.assertEqual(part["kind"], "media")
        media = part["media"]
        self.assertEqual(media["kind"], "image")
        self.assertEqual(media["mime"], "image/png")
        self.assertEqual(media["name"], "photo.png")
        self.assertEqual(media["size"], len(PNG))
        self.assertEqual(media["caption"], "look")
        self.assertTrue(media["id"])
        self.assertNotIn(self.tmp.name, json.dumps(part))
        self.assertNotIn("[media]", json.dumps(part))

    def test_kind_follows_mime_not_label(self):
        path = self._file("clip.mp3", b"ID3" + b"x" * 32)
        self.adapter.send_media(
            CHAT, MediaRef(path=path, mime="audio/mpeg", kind="image"))
        media = self.adapter.take_parts("web:console")[0]["media"]
        self.assertEqual(media["kind"], "audio")

    def test_hostile_mime_downgrades_to_opaque_download(self):
        path = self._file("page.html", b"<script>alert(1)</script>")
        self.adapter.send_media(
            CHAT, MediaRef(path=path, mime="text/html", kind="image",
                           name="../../etc/passwd"))
        media = self.adapter.take_parts("web:console")[0]["media"]
        self.assertEqual(media["mime"], "application/octet-stream")
        self.assertEqual(media["kind"], "document")
        self.assertNotIn("/", media["name"])
        self.assertNotIn("..", media["name"].split(".")[0])

    def test_missing_oversized_and_view_once_are_honest(self):
        self.adapter.send_media(
            CHAT, MediaRef(path="/srv/private/gone.jpg"), caption="gone")
        part = self.adapter.take_parts("web:console")[0]
        self.assertIn("media unavailable", part)
        self.assertNotIn("/srv/private", part)

        path = self._file("big.bin", b"x" * 64)
        old = web_mod._MAX_MEDIA_BYTES
        web_mod._MAX_MEDIA_BYTES = 16
        try:
            self.adapter.send_media(
                CHAT, MediaRef(path=path, kind="document"))
        finally:
            web_mod._MAX_MEDIA_BYTES = old
        part = self.adapter.take_parts("web:console")[0]
        self.assertIn("too large", part)

        path = self._file("once.png", PNG)
        self.adapter.send_media(
            CHAT, MediaRef(path=path, mime="image/png",
                           kind="image", view_once=True))
        part = self.adapter.take_parts("web:console")[0]
        self.assertIn("view-once", part)

    def test_two_sessions_both_get_the_media_part(self):
        path = self._file("photo.png", PNG)
        self.adapter.note_session("web:console", "tab-a")
        self.adapter.note_session("web:console", "tab-b")
        self.adapter.send_media(
            CHAT, MediaRef(path=path, mime="image/png", kind="image"))
        for tab in ("tab-a", "tab-b"):
            parts, dropped = self.adapter.drain_parts(
                "web:console", tab)
            self.assertEqual(dropped, 0)
            self.assertEqual(len(parts), 1)
            self.assertEqual(parts[0]["kind"], "media")


class MediaServeTests(unittest.TestCase):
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
        self.base = f"http://127.0.0.1:{self.adapter.port}"

    def _media_id(self, name="photo.png", data=PNG, **kw):
        path = pathlib.Path(self.tmp.name) / name
        path.write_bytes(data)
        kw.setdefault("mime", "image/png")
        kw.setdefault("kind", "image")
        self.adapter.send_media(CHAT, MediaRef(path=str(path), **kw))
        return self.adapter.take_parts("web:console")[0]["media"]["id"]

    def test_bytes_serve_with_safe_headers(self):
        media_id = self._media_id()
        status, headers, raw = _http(
            "GET", f"{self.base}/console/media?id={media_id}",
            {"X-Console-Token": CONSOLE_SECRET})
        self.assertEqual(status, 200)
        self.assertEqual(raw, PNG)
        self.assertEqual(headers.get("Content-Type"), "image/png")
        self.assertIn("inline", headers.get("Content-Disposition", ""))
        self.assertEqual(headers.get("X-Content-Type-Options"),
                         "nosniff")
        self.assertNotIn(self.tmp.name, str(headers))

    def test_auth_required_and_bad_id_refused(self):
        media_id = self._media_id()
        status, _h, _r = _http(
            "GET", f"{self.base}/console/media?id={media_id}")
        self.assertEqual(status, 403)
        status, _h, raw = _http(
            "GET", f"{self.base}/console/media?id=../etc",
            {"X-Console-Token": CONSOLE_SECRET})
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(raw).get("code"),
                         "invalid_media_id")

    def test_unknown_and_expired_are_honest_410(self):
        status, _h, raw = _http(
            "GET", f"{self.base}/console/media?id={'a' * 32}",
            {"X-Console-Token": CONSOLE_SECRET})
        self.assertEqual(status, 410)
        self.assertEqual(json.loads(raw).get("code"),
                         "media_unavailable")
        media_id = self._media_id()
        self.adapter._media[media_id]["expires"] = time.time() - 1
        status, _h, _r = _http(
            "GET", f"{self.base}/console/media?id={media_id}",
            {"X-Console-Token": CONSOLE_SECRET})
        self.assertEqual(status, 410)

    def test_vanished_file_is_410_not_blank(self):
        media_id = self._media_id()
        pathlib.Path(self.tmp.name, "photo.png").unlink()
        status, _h, _r = _http(
            "GET", f"{self.base}/console/media?id={media_id}",
            {"X-Console-Token": CONSOLE_SECRET})
        self.assertEqual(status, 410)

    def test_range_request_for_playable_media(self):
        media_id = self._media_id(
            name="song.mp3", data=b"0123456789" * 10,
            mime="audio/mpeg", kind="audio")
        status, headers, raw = _http(
            "GET", f"{self.base}/console/media?id={media_id}",
            {"X-Console-Token": CONSOLE_SECRET,
             "Range": "bytes=10-19"})
        self.assertEqual(status, 206)
        self.assertEqual(raw, b"0123456789")
        self.assertEqual(headers.get("Content-Range"),
                         "bytes 10-19/100")
        status, _h, _r = _http(
            "GET", f"{self.base}/console/media?id={media_id}",
            {"X-Console-Token": CONSOLE_SECRET,
             "Range": "bytes=500-600"})
        self.assertEqual(status, 416)

    def test_console_page_renders_media_via_blob(self):
        status, _h, raw = _http("GET", f"{self.base}/console")
        self.assertEqual(status, 200)
        body = raw.decode()
        self.assertIn("/console/media?id=", body)
        self.assertIn("createObjectURL", body)
        self.assertIn("X-Console-Token", body)
        self.assertNotIn(CONSOLE_SECRET, body)
        self.assertNotIn("?token=", body)


class MediaBridgeTests(unittest.TestCase):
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
            types.SimpleNamespace(), token=OWNER,
            console_origin=f"http://127.0.0.1:{self.adapter.port}",
            console_token=CONSOLE_SECRET)

    def _media_id(self):
        path = pathlib.Path(self.tmp.name) / "photo.png"
        path.write_bytes(PNG)
        self.adapter.send_media(
            CHAT, MediaRef(path=str(path), mime="image/png",
                           kind="image"), caption="via bridge")
        return self.adapter.take_parts("web:console")[0]["media"]["id"]

    def test_owner_fetches_bytes_through_bridge(self):
        media_id = self._media_id()
        status, payload = self.api.dispatch(
            "GET", "/console/media", {}, {"id": media_id},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertIsInstance(payload, RawResponse)
        self.assertEqual(payload.body, PNG)
        self.assertEqual(payload.content_type, "image/png")
        self.assertIn("inline",
                      payload.headers.get("Content-Disposition", ""))
        self.assertNotIn(CONSOLE_SECRET, str(payload.headers))
        self.assertNotIn(self.tmp.name, str(payload.headers))

    def test_non_owner_and_bad_id_refused(self):
        media_id = self._media_id()
        status, _payload = self.api.dispatch(
            "GET", "/console/media", {}, {"id": media_id},
            principal=DEFAULT_PRINCIPAL)
        self.assertEqual(status, 403)
        status, payload = self.api.dispatch(
            "GET", "/console/media", {}, {"id": "../../etc"},
            principal=OWNER_PRINCIPAL)
        self.assertEqual((status, payload.get("code")),
                         (400, "invalid_media_id"))

    def test_expired_media_is_distinct_410_through_bridge(self):
        media_id = self._media_id()
        self.adapter._media[media_id]["expires"] = time.time() - 1
        status, payload = self.api.dispatch(
            "GET", "/console/media", {}, {"id": media_id},
            principal=OWNER_PRINCIPAL)
        self.assertEqual((status, payload.get("code")),
                         (410, "media_unavailable"))

    def test_unconfigured_bridge_is_honest_503(self):
        api = APIServer(types.SimpleNamespace(), token=OWNER,
                        console_origin="",
                        console_token=CONSOLE_SECRET)
        status, payload = api.dispatch(
            "GET", "/console/media", {}, {"id": "a" * 32},
            principal=OWNER_PRINCIPAL)
        self.assertEqual((status, payload.get("code")),
                         (503, "console_not_configured"))


class MediaUiWiringTests(unittest.TestCase):
    def test_ui_fetches_blob_with_header_never_token_url(self):
        self.assertIn('apiBlob("/console/media?id="', JS)
        self.assertIn("createObjectURL", JS)
        self.assertIn("chatAddMedia", JS)
        self.assertIn('"audio"', JS)
        self.assertIn('"video"', JS)
        self.assertIn("Media unavailable", JS)
        self.assertNotIn("/console/media?id=\" + encodeURIComponent("
                         "media.id) + \"&token", JS)
        self.assertIn(".chat-media-img", CSS)


if __name__ == "__main__":
    unittest.main()
