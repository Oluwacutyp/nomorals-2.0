"""Devon web multi-attachment: several files on one message.

Before: one attachment per web/console message — a recording and a
picked file replaced each other, and sending three photos meant
three messages. After: up to ten attachments (20 MB each, 50 MB
total) ride one POST /console/message as an atomic batch, delivered
as one ChatMessage with multiple MediaRefs (voice flagged per
attachment), synced as one transcript entry carrying every
descriptor so other devices render all of them. One bad file
refuses the whole message naming that file — nothing is silently
dropped, recorded or half-delivered — and the legacy singular
``attachment`` field still works.
"""
import base64
import json
import pathlib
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
from nomorals.social.chat.web import (
    WebAdapter,
    _CONSOLE_PAGE,
    _decode_attachments,
)

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
HTML = (ROOT / "web/vercel/index.html").read_text()
CONSOLE_SECRET = "console-secret-xyz"
PNG = b"\x89PNG\r\n\x1a\nfake-png-bytes"


def _b64(body):
    return base64.b64encode(body).decode()


def _att(name, mime, body, **extra):
    return {"name": name, "mime": mime, "data_b64": _b64(body),
            **extra}


def _http(method, url, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={"Content-Type": "application/json",
                 **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read()


class DecodeBatchTests(unittest.TestCase):
    def test_batch_and_legacy_shapes(self):
        batch = _decode_attachments({"attachments": [
            _att("a.png", "image/png", PNG),
            _att("note.ogg", "audio/ogg", b"OggS", voice=True),
            _att("doc.pdf", "application/pdf", b"%PDF-1"),
        ]})
        self.assertEqual(len(batch), 1)
        decoded = batch[0]
        self.assertEqual([d[3] for d in decoded],
                         ["image", "audio", "document"])
        self.assertEqual([d[4] for d in decoded],
                         [False, True, False])
        legacy = _decode_attachments(
            {"attachment": _att("a.png", "image/png", PNG)})
        self.assertEqual(len(legacy[0]), 1)
        self.assertEqual(_decode_attachments({}), ([],))

    def test_atomic_refusal_names_the_bad_file(self):
        status, payload = _decode_attachments({"attachments": [
            _att("good.png", "image/png", PNG),
            {"name": "broken.png", "mime": "image/png",
             "data_b64": "!!!"},
            _att("later.pdf", "application/pdf", b"%PDF-1"),
        ]})
        self.assertEqual(status, 400)
        self.assertEqual(payload["code"], "invalid_attachment")
        self.assertEqual(payload["attachment_index"], 1)
        self.assertIn("attachment 2 (broken.png)",
                      payload["error"])
        self.assertIn("nothing was sent", payload["error"])
        # Voice flag on a non-audio file is refused per-file too.
        status, payload = _decode_attachments({"attachments": [
            _att("a.png", "image/png", PNG, voice=True)]})
        self.assertEqual(status, 400)
        self.assertIn("voice note must be audio", payload["error"])

    def test_count_total_and_both_fields_refused(self):
        many = [_att(f"f{i}.png", "image/png", PNG)
                for i in range(11)]
        status, payload = _decode_attachments(
            {"attachments": many})
        self.assertEqual((status, payload["code"]),
                         (400, "too_many_attachments"))
        old = web_mod._MAX_UPLOAD_TOTAL_BYTES
        web_mod._MAX_UPLOAD_TOTAL_BYTES = len(PNG) + 2
        try:
            status, payload = _decode_attachments({"attachments": [
                _att("a.png", "image/png", PNG),
                _att("b.png", "image/png", PNG)]})
            self.assertEqual((status, payload["code"]),
                             (413, "attachments_too_large"))
        finally:
            web_mod._MAX_UPLOAD_TOTAL_BYTES = old
        status, payload = _decode_attachments({
            "attachment": _att("a.png", "image/png", PNG),
            "attachments": [_att("b.png", "image/png", PNG)]})
        self.assertEqual(status, 400)
        self.assertIn("not both", payload["error"])
        status, payload = _decode_attachments(
            {"attachments": "nope"})
        self.assertEqual(status, 400)


class MultiAttachHttpTests(unittest.TestCase):
    def _started(self, token=""):
        adapter = WebAdapter(host="127.0.0.1", port=0, token=token)
        self.received = []

        def handler(message):
            self.received.append(message)
            adapter.send(message.chat, "got them")

        self.assertTrue(adapter.start(handler))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        return adapter

    def test_three_files_one_message_syncs_all(self):
        adapter = self._started(token=CONSOLE_SECRET)
        base = f"http://127.0.0.1:{adapter.port}"
        auth = {"X-Console-Token": CONSOLE_SECRET}
        status, _h, raw = _http(
            "POST", base + "/console/message",
            {"text": "all three", "session_id": "tab-1",
             "attachments": [
                 {**_att("photo.png", "image/png", PNG),
                  "path": "/secret/evil", "person_id": "forged"},
                 _att("note.ogg", "audio/ogg", b"OggS-voice",
                      voice=True),
                 _att("doc.pdf", "application/pdf", b"%PDF-1"),
             ]}, auth)
        self.assertEqual(status, 200, raw)
        payload = json.loads(raw)
        self.assertEqual(len(payload["attachments"]), 3)
        self.assertEqual(payload["media"]["id"],
                         payload["attachments"][0]["id"])
        self.assertTrue(payload["attachments"][1]["voice"])
        self.assertNotIn("/secret", raw.decode())
        self.assertNotIn(CONSOLE_SECRET, raw.decode())
        # One runtime message, three MediaRefs, voice flagged.
        self.assertEqual(len(self.received), 1)
        message = self.received[0]
        self.assertEqual(message.text, "all three")
        self.assertEqual([m.kind for m in message.media],
                         ["image", "voice", "document"])
        self.assertEqual([m.is_voice for m in message.media],
                         [False, True, False])
        self.assertEqual(
            message.meta["web_attachment_ids"],
            [d["id"] for d in payload["attachments"]])
        # Synced transcript: one entry carrying every descriptor.
        status, _h, raw = _http(
            "GET", base + "/console/transcript?after=0",
            headers=auth)
        self.assertEqual(status, 200, raw)
        entry = json.loads(raw)["entries"][0]
        self.assertEqual(
            [d["name"] for d in entry["attachments"]],
            ["photo.png", "note.ogg", "doc.pdf"])
        self.assertEqual(entry["media"]["name"], "photo.png")
        self.assertNotIn("/secret", raw.decode())
        # Every descriptor re-fetches header-only (other device).
        for descriptor in payload["attachments"]:
            status, _h, body = _http(
                "GET",
                base + "/console/media?id=" + descriptor["id"],
                headers=auth)
            self.assertEqual(status, 200)
            self.assertTrue(body)

    def test_bad_file_refuses_whole_batch_nothing_recorded(self):
        adapter = self._started(token=CONSOLE_SECRET)
        base = f"http://127.0.0.1:{adapter.port}"
        auth = {"X-Console-Token": CONSOLE_SECRET}
        status, _h, raw = _http(
            "POST", base + "/console/message",
            {"text": "batch", "attachments": [
                _att("good.png", "image/png", PNG),
                {"name": "broken.png", "mime": "image/png",
                 "data_b64": "!!!"},
            ]}, auth)
        self.assertEqual(status, 400, raw)
        payload = json.loads(raw)
        self.assertIn("broken.png", payload["error"])
        self.assertEqual(self.received, [])
        status, _h, raw = _http(
            "GET", base + "/console/transcript?after=0",
            headers=auth)
        self.assertEqual(json.loads(raw)["entries"], [])

    def test_legacy_singular_still_works(self):
        adapter = self._started()
        base = f"http://127.0.0.1:{adapter.port}"
        status, _h, raw = _http(
            "POST", base + "/console/message",
            {"text": "", "attachment":
             _att("photo.png", "image/png", PNG)})
        self.assertEqual(status, 200, raw)
        payload = json.loads(raw)
        self.assertEqual(len(payload["attachments"]), 1)
        self.assertEqual(len(self.received[0].media), 1)


class MultiAttachBridgeTests(unittest.TestCase):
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
            types.SimpleNamespace(), token="owner-token",
            console_origin=f"http://127.0.0.1:{adapter.port}",
            console_token=CONSOLE_SECRET)
        return api, adapter

    def test_batch_through_bridge_and_sync(self):
        api, _adapter = self._api_with_real_adapter()
        status, payload = api.dispatch(
            "POST", "/console/message",
            {"text": "from laptop", "session_id": "tab-laptop",
             "attachments": [
                 {**_att("photo.png", "image/png", PNG),
                  "path": "/secret/evil"},
                 _att("note.ogg", "audio/ogg", b"OggS",
                      voice=True),
             ]},
            {}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(len(payload["attachments"]), 2)
        self.assertNotIn("/secret", json.dumps(payload))
        self.assertNotIn(CONSOLE_SECRET, json.dumps(payload))
        self.assertEqual(len(self.received[0].media), 2)
        status, payload = api.dispatch(
            "GET", "/console/transcript", {}, {"after": "0"},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(
            [d["name"] for d in
             payload["entries"][0]["attachments"]],
            ["photo.png", "note.ogg"])

    def test_bridge_refusals_are_honest_and_atomic(self):
        api, _adapter = self._api_with_real_adapter()
        body = {"text": "", "attachments": [
            _att("a.png", "image/png", PNG),
            _att("b.png", "image/png", PNG)]}
        status, _payload = api.dispatch(
            "POST", "/console/message", body, {},
            principal=DEFAULT_PRINCIPAL)
        self.assertEqual(status, 403)
        # Too many files refused before upstream.
        status, payload = api.dispatch(
            "POST", "/console/message",
            {"text": "", "attachments": [
                _att(f"f{i}.png", "image/png", PNG)
                for i in range(11)]},
            {}, principal=OWNER_PRINCIPAL)
        self.assertEqual((status, payload["code"]),
                         (400, "too_many_attachments"))
        # Total cap refused before upstream, naming the remedy.
        old = api_server._CONSOLE_UPLOAD_TOTAL_MAX_BYTES
        api_server._CONSOLE_UPLOAD_TOTAL_MAX_BYTES = len(PNG) + 2
        try:
            status, payload = api.dispatch(
                "POST", "/console/message", body, {},
                principal=OWNER_PRINCIPAL)
            self.assertEqual((status, payload["code"]),
                             (413, "attachments_too_large"))
        finally:
            api_server._CONSOLE_UPLOAD_TOTAL_MAX_BYTES = old
        # Adapter per-file verdict relays with the file named.
        status, payload = api.dispatch(
            "POST", "/console/message",
            {"text": "", "attachments": [
                _att("good.png", "image/png", PNG),
                {"name": "broken.png", "mime": "image/png",
                 "data_b64": "nope!!"}]},
            {}, principal=OWNER_PRINCIPAL)
        self.assertEqual((status, payload["code"]),
                         (400, "invalid_attachment"))
        self.assertIn("broken.png", payload["error"])
        self.assertEqual(self.received, [])


class MultiAttachUiWiringTests(unittest.TestCase):
    def test_vercel_ui_multi_pick(self):
        self.assertIn('id="chat-attach" type="file" multiple', HTML)
        self.assertIn('id="chat-attach-list"', HTML)
        self.assertIn("pickedFiles", JS)
        self.assertIn("MAX_ATTACHMENTS = 10", JS)
        self.assertIn("50 MB total limit", JS)
        self.assertIn("payload.attachments = attachments", JS)
        self.assertIn("renderPicked", JS)
        self.assertNotIn("?token=", JS)

    def test_console_page_multi_pick(self):
        self.assertIn('id="attach" type="file" multiple',
                      _CONSOLE_PAGE)
        self.assertIn('id="attachlist"', _CONSOLE_PAGE)
        self.assertIn("pickedFiles", _CONSOLE_PAGE)
        self.assertIn("MAX_ATTACHMENTS=10", _CONSOLE_PAGE)
        self.assertIn("50 MB total limit", _CONSOLE_PAGE)
        self.assertIn("payload.attachments=attachments",
                      _CONSOLE_PAGE)
        self.assertIn("addAttachments(list,d.entry_id,d.seq",
                      _CONSOLE_PAGE)
        self.assertNotIn(CONSOLE_SECRET, _CONSOLE_PAGE)
        self.assertNotIn("?token=", _CONSOLE_PAGE)


if __name__ == "__main__":
    unittest.main()
