"""Devon web upload: photo/file/voice note from the web composer.

Before: both web UIs were text-only — the owner could send Devon
a photo, file or voice note from Telegram/WhatsApp but not from
the web. After: one bounded, type-validated attachment rides
POST /console/message (base64 JSON, header-only auth), is stored
under an opaque id in the same media registry as media replies
(so the synced transcript re-fetches it on other devices), and is
delivered into the runtime as the same ChatMessage + MediaRef
shape other platforms' inbound media takes, caption in text,
voice notes flagged for STT. Failures are honest codes and
nothing is recorded or delivered for a refused upload.
"""
import base64
import json
import pathlib
import tempfile
import time
import types
import unittest
import urllib.error
import urllib.request

from nomorals.api import server as api_server
from nomorals.api.server import (
    DEFAULT_PRINCIPAL,
    OWNER_PRINCIPAL,
    APIServer,
)
from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import WebAdapter, _decode_attachment

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
HTML = (ROOT / "web/vercel/index.html").read_text()
CONSOLE_SECRET = "console-secret-upload-test"
PNG = b"\x89PNG\r\n\x1a\nfake-png-bytes"


def _b64(body):
    return base64.b64encode(body).decode()


def _http(method, url, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read()


class DecodeAttachmentTests(unittest.TestCase):
    def test_valid_image_and_voice(self):
        body, name, mime, kind, voice = _decode_attachment({
            "name": "../photo.png", "mime": "image/png",
            "data_b64": _b64(PNG)})
        self.assertEqual((body, name, mime, kind, voice),
                         (PNG, "photo.png", "image/png",
                          "image", False))
        _b, _n, mime, kind, voice = _decode_attachment({
            "name": "note.ogg", "mime": "audio/ogg",
            "data_b64": _b64(b"OggS"), "voice": True})
        self.assertEqual((mime, kind, voice),
                         ("audio/ogg", "audio", True))

    def test_dangerous_types_downgrade_to_document(self):
        for name, mime in (("x.html", "text/html"),
                           ("x.svg", "image/svg+xml")):
            _b, _n, got_mime, kind, _v = _decode_attachment({
                "name": name, "mime": mime,
                "data_b64": _b64(b"<script>1</script>")})
            self.assertEqual(got_mime, "application/octet-stream")
            self.assertEqual(kind, "document")

    def test_refusals_are_honest(self):
        cases = [
            ("nope", 400, "invalid_attachment"),
            ({"name": "a.png"}, 400, "invalid_attachment"),
            ({"name": "a.png", "mime": "image/png",
              "data_b64": "!!!"}, 400, "invalid_attachment"),
            ({"name": "a.png", "mime": "image/png",
              "data_b64": _b64(b"")}, 400, "invalid_attachment"),
            ({"name": "a.png", "mime": "image/png",
              "data_b64": _b64(PNG), "voice": True},
             400, "invalid_attachment"),
        ]
        for raw, status, code in cases:
            got = _decode_attachment(raw)
            self.assertEqual((got[0], got[1]["code"]),
                             (status, code), raw)
        old = web_mod._MAX_UPLOAD_BYTES
        web_mod._MAX_UPLOAD_BYTES = 4
        try:
            got = _decode_attachment({
                "name": "a.png", "mime": "image/png",
                "data_b64": _b64(PNG)})
            self.assertEqual((got[0], got[1]["code"]),
                             (413, "attachment_too_large"))
        finally:
            web_mod._MAX_UPLOAD_BYTES = old


class UploadHttpTests(unittest.TestCase):
    def _started(self, token="", media_dir="", transcript_dir=""):
        adapter = WebAdapter(host="127.0.0.1", port=0, token=token,
                             media_dir=media_dir,
                             transcript_dir=transcript_dir)
        self.received = []

        def handler(message):
            self.received.append(message)
            adapter.send(message.chat, "got it")

        self.assertTrue(adapter.start(handler))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        return adapter

    def test_photo_with_caption_delivers_and_syncs(self):
        adapter = self._started(token=CONSOLE_SECRET)
        base = f"http://127.0.0.1:{adapter.port}"
        auth = {"X-Console-Token": CONSOLE_SECRET}
        status, _h, raw = _http(
            "POST", base + "/console/message",
            {"text": "look at this", "session_id": "tab-1",
             "attachment": {"name": "photo.png",
                            "mime": "image/png",
                            "data_b64": _b64(PNG),
                            "path": "/secret/evil",
                            "person_id": "forged"}}, auth)
        self.assertEqual(status, 200, raw)
        payload = json.loads(raw)
        descriptor = payload["media"]
        self.assertEqual(descriptor["kind"], "image")
        self.assertEqual(descriptor["caption"], "look at this")
        self.assertNotIn("/secret", raw.decode())
        self.assertNotIn(CONSOLE_SECRET, raw.decode())
        # Same inbound shape as other platforms.
        self.assertEqual(len(self.received), 1)
        message = self.received[0]
        self.assertEqual(message.text, "look at this")
        self.assertEqual(message.chat.key, "web:console")
        self.assertEqual(len(message.media), 1)
        ref = message.media[0]
        self.assertEqual((ref.kind, ref.mime, ref.name),
                         ("image", "image/png", "photo.png"))
        self.assertEqual(pathlib.Path(ref.path).read_bytes(), PNG)
        self.assertNotIn("person_id", message.meta)
        # Synced transcript carries the descriptor, no path.
        entry = adapter.transcript()["entries"][0]
        self.assertEqual(entry["role"], "you")
        self.assertEqual(entry["media"]["id"], descriptor["id"])
        self.assertNotIn(ref.path, json.dumps(entry))
        # Another device re-fetches the bytes header-only.
        status, _h, raw = _http(
            "GET", base + "/console/media?id=" + descriptor["id"],
            None, auth)
        self.assertEqual((status, raw), (200, PNG))

    def test_voice_note_without_text(self):
        adapter = self._started()
        base = f"http://127.0.0.1:{adapter.port}"
        status, _h, raw = _http(
            "POST", base + "/console/message",
            {"text": "", "session_id": "tab-1",
             "attachment": {"name": "note.ogg",
                            "mime": "audio/ogg",
                            "data_b64": _b64(b"OggSvoice"),
                            "voice": True}})
        self.assertEqual(status, 200, raw)
        ref = self.received[0].media[0]
        self.assertEqual(ref.kind, "voice")
        self.assertTrue(ref.is_voice)
        entry = adapter.transcript()["entries"][0]
        self.assertEqual(entry["text"], "[audio: note.ogg]")
        self.assertEqual(entry["media"]["kind"], "audio")

    def test_refused_upload_records_and_delivers_nothing(self):
        adapter = self._started(token=CONSOLE_SECRET)
        base = f"http://127.0.0.1:{adapter.port}"
        auth = {"X-Console-Token": CONSOLE_SECRET}
        body = {"text": "", "attachment": {
            "name": "a.png", "mime": "image/png",
            "data_b64": "not-base64!!"}}
        status, _h, raw = _http(
            "POST", base + "/console/message", body, auth)
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(raw)["code"],
                         "invalid_attachment")
        # Query-token auth is refused even with a valid header.
        status, _h, raw = _http(
            "POST", base + "/console/message?token=" + CONSOLE_SECRET,
            {"text": "hi", "attachment": {
                "name": "a.png", "mime": "image/png",
                "data_b64": _b64(PNG)}}, auth)
        self.assertEqual(status, 403)
        self.assertEqual(json.loads(raw)["code"], "token_in_query")
        self.assertNotIn(CONSOLE_SECRET, raw.decode())
        # No token at all.
        status, _h, _raw = _http(
            "POST", base + "/console/message", body)
        self.assertEqual(status, 403)
        self.assertEqual(self.received, [])
        self.assertEqual(adapter.transcript()["entries"], [])

    def test_upload_survives_restart_inside_ttl(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = self._started(media_dir=tmp, transcript_dir=tmp)
            base = f"http://127.0.0.1:{first.port}"
            status, _h, raw = _http(
                "POST", base + "/console/message",
                {"text": "keep", "attachment": {
                    "name": "doc.pdf",
                    "mime": "application/pdf",
                    "data_b64": _b64(b"%PDF-fake")}})
            self.assertEqual(status, 200, raw)
            media_id = json.loads(raw)["media"]["id"]
            first.stop()
            second = WebAdapter(host="127.0.0.1", port=0,
                                media_dir=tmp, transcript_dir=tmp)
            found = second.media_bytes(media_id)
            self.assertIsNotNone(found)
            self.assertEqual(found[0], b"%PDF-fake")
            entry = second.transcript()["entries"][0]
            self.assertEqual(entry["media"]["id"], media_id)
            index = (pathlib.Path(tmp) / "index.json").read_text()
            self.assertNotIn(CONSOLE_SECRET, index)

    def test_text_only_and_empty_still_behave(self):
        adapter = self._started()
        base = f"http://127.0.0.1:{adapter.port}"
        status, _h, raw = _http(
            "POST", base + "/console/message", {"text": "hi"})
        self.assertEqual(status, 200, raw)
        self.assertNotIn("media", json.loads(raw))
        status, _h, raw = _http(
            "POST", base + "/console/message", {"text": "  "})
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(raw)["code"], "text_required")


class UploadBridgeTests(unittest.TestCase):
    def _api_with_real_adapter(self):
        adapter = WebAdapter(host="127.0.0.1", port=0,
                             token=CONSOLE_SECRET)
        self.received = []

        def handler(message):
            self.received.append(message)
            adapter.send(message.chat, "bridged reply")

        self.assertTrue(adapter.start(handler))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        api = APIServer(
            types.SimpleNamespace(), token="owner-tok",
            console_origin=f"http://127.0.0.1:{adapter.port}",
            console_token=CONSOLE_SECRET)
        return api, adapter

    def test_end_to_end_upload_through_bridge(self):
        api, _adapter = self._api_with_real_adapter()
        status, payload = api.dispatch(
            "POST", "/console/message",
            {"text": "from laptop", "session_id": "tab-laptop",
             "attachment": {"name": "photo.png",
                            "mime": "image/png",
                            "data_b64": _b64(PNG),
                            "path": "/secret/evil"}},
            {}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["media"]["kind"], "image")
        self.assertNotIn("/secret", json.dumps(payload))
        self.assertNotIn(CONSOLE_SECRET, json.dumps(payload))
        self.assertEqual(len(self.received[0].media), 1)
        # Phone sees the attachment in the synced transcript.
        status, payload = api.dispatch(
            "GET", "/console/transcript", {}, {"after": "0"},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["entries"][0]["media"]["name"],
                         "photo.png")

    def test_bridge_owner_only_and_honest_refusals(self):
        api, _adapter = self._api_with_real_adapter()
        body = {"text": "", "attachment": {
            "name": "a.png", "mime": "image/png",
            "data_b64": _b64(PNG)}}
        status, _payload = api.dispatch(
            "POST", "/console/message", body, {},
            principal=DEFAULT_PRINCIPAL)
        self.assertEqual(status, 403)
        self.assertEqual(self.received, [])
        # Adapter validation verdict relays, not a generic 502.
        status, payload = api.dispatch(
            "POST", "/console/message",
            {"text": "", "attachment": {
                "name": "a.png", "mime": "image/png",
                "data_b64": "nope!!"}},
            {}, principal=OWNER_PRINCIPAL)
        self.assertEqual((status, payload["code"]),
                         (400, "invalid_attachment"))
        # Oversized base64 refused before upstream.
        old = api_server._CONSOLE_UPLOAD_MAX_BYTES
        api_server._CONSOLE_UPLOAD_MAX_BYTES = 4
        try:
            status, payload = api.dispatch(
                "POST", "/console/message", body, {},
                principal=OWNER_PRINCIPAL)
            self.assertEqual((status, payload["code"]),
                             (413, "attachment_too_large"))
        finally:
            api_server._CONSOLE_UPLOAD_MAX_BYTES = old
        self.assertEqual(self.received, [])


class UploadUiWiringTests(unittest.TestCase):
    def test_vercel_ui_attaches_and_sends(self):
        self.assertIn('id="chat-attach"', HTML)
        self.assertIn('id="chat-voice"', HTML)
        self.assertIn("fileToB64", JS)
        self.assertIn("data_b64: b64", JS)
        self.assertIn("20 MB upload limit", JS)
        self.assertIn('role: "user"', JS)
        self.assertNotIn("?token=", JS)

    def test_console_page_attaches_and_sends(self):
        from nomorals.social.chat.web import _CONSOLE_PAGE
        self.assertIn('id="attach"', _CONSOLE_PAGE)
        self.assertIn('id="voice"', _CONSOLE_PAGE)
        self.assertIn("data_b64:b64", _CONSOLE_PAGE)
        self.assertIn("20 MB upload limit", _CONSOLE_PAGE)
        self.assertIn('addMedia(d.media,d.entry_id,d.seq,"you")',
                      _CONSOLE_PAGE)
        self.assertNotIn(CONSOLE_SECRET, _CONSOLE_PAGE)
        self.assertNotIn("?token=", _CONSOLE_PAGE)


if __name__ == "__main__":
    unittest.main()
