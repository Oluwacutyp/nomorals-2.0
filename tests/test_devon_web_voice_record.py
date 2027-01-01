"""Devon web voice recording: record a voice note in the browser.

Before: voice notes could only be uploaded as flagged audio files;
neither web UI could record. After: both UIs capture with
MediaRecorder (preview/cancel/re-record before send, 5:00 and the
20 MB upload cap enforced while recording, unsupported browser and
denied microphone permission said in words) and send through the
landed upload path flagged voice, so Devon receives the same
MediaRef shape a Telegram voice note takes and the synced
transcript renders it playable on other devices.
"""
import base64
import json
import pathlib
import re
import shutil
import subprocess
import time
import unittest
import urllib.error
import urllib.request

from nomorals.social.chat.web import (
    WebAdapter, _CONSOLE_PAGE, _decode_attachment)

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
HTML = (ROOT / "web/vercel/index.html").read_text()
SECRET = "voice-record-test-secret"
WEBM = b"\x1aE\xdf\xa3fake-webm-voice-bytes"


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


class RecordedMimeTests(unittest.TestCase):
    def test_browser_recorded_types_decode_as_voice(self):
        # What MediaRecorder actually reports per browser family,
        # codec parameters included; the client strips parameters
        # and the adapter honours the base type inside the allowlist.
        cases = [
            ("voice-note.webm", "audio/webm;codecs=opus",
             "audio/webm"),
            ("voice-note.webm", "audio/webm", "audio/webm"),
            ("voice-note.m4a", "audio/mp4", "audio/mp4"),
            ("voice-note.ogg", "audio/ogg;codecs=opus", "audio/ogg"),
            ("voice-note.aac", "audio/aac", "audio/aac"),
        ]
        for name, asserted, want_mime in cases:
            body, got_name, mime, kind, voice = _decode_attachment({
                "name": name, "mime": asserted,
                "data_b64": _b64(WEBM), "voice": True})
            self.assertEqual(
                (body, got_name, mime, kind, voice),
                (WEBM, name, want_mime, "audio", True), asserted)


class RecordedVoiceHttpTests(unittest.TestCase):
    def test_recorded_voice_note_delivers_syncs_and_refetches(self):
        adapter = WebAdapter(host="127.0.0.1", port=0, token=SECRET)
        received = []

        def handler(message):
            received.append(message)
            adapter.send(message.chat, "heard you")

        self.assertTrue(adapter.start(handler))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        base = f"http://127.0.0.1:{adapter.port}"
        auth = {"X-Console-Token": SECRET}
        # Exactly what the recorder sends: no caption needed.
        status, _h, raw = _http(
            "POST", base + "/console/message",
            {"text": "", "session_id": "tab-1",
             "attachment": {"name": "voice-note.webm",
                            "mime": "audio/webm",
                            "data_b64": _b64(WEBM),
                            "voice": True}}, auth)
        self.assertEqual(status, 200, raw)
        self.assertNotIn(SECRET, raw.decode())
        descriptor = json.loads(raw)["media"]
        self.assertEqual(descriptor["kind"], "audio")
        self.assertEqual(descriptor["mime"], "audio/webm")
        self.assertEqual(descriptor["name"], "voice-note.webm")
        # Same inbound shape as a Telegram voice note (STT routing).
        self.assertEqual(len(received), 1)
        ref = received[0].media[0]
        self.assertEqual(ref.kind, "voice")
        self.assertTrue(ref.is_voice)
        self.assertEqual(pathlib.Path(ref.path).read_bytes(), WEBM)
        # Synced transcript carries the descriptor only, so another
        # device renders it playable and re-fetches header-only.
        entry = adapter.transcript()["entries"][0]
        self.assertEqual(entry["role"], "you")
        self.assertEqual(entry["media"]["id"], descriptor["id"])
        self.assertNotIn(ref.path, json.dumps(entry))
        status, _h, raw = _http(
            "GET", base + "/console/media?id=" + descriptor["id"],
            None, auth)
        self.assertEqual((status, raw), (200, WEBM))


class VoiceRecordUiWiringTests(unittest.TestCase):
    def test_vercel_ui_records_previews_and_sends_voice(self):
        for marker in ('id="chat-record"', 'id="chat-record-state"',
                       'id="chat-record-preview"',
                       'id="chat-record-audio"',
                       'id="chat-record-discard"',
                       'id="chat-record-again"'):
            self.assertIn(marker, HTML)
        for marker in ("MediaRecorder", "getUserMedia",
                       "MAX_RECORD_MS = 300000",
                       "MAX_UPLOAD_BYTES = 20000000",
                       "pickRecordMime", "audio/webm;codecs=opus",
                       "audio/mp4", "voice-note.",
                       "recordedFile", "!!recordedFile",
                       "Stop the recording first",
                       "Microphone permission was denied",
                       "isn't supported in this",
                       "No microphone was found",
                       "over the 20 MB upload",
                       "preview it, then Send",
                       "clearRecording()"):
            self.assertIn(marker, JS)
        self.assertNotIn("?token=", JS)

    def test_console_page_records_previews_and_sends_voice(self):
        for marker in ('id="record"', 'id="recstate"',
                       'id="recpreview"', 'id="recaudio"',
                       'id="recdiscard"', 'id="recagain"',
                       "MediaRecorder", "getUserMedia",
                       "MAX_RECORD_MS=300000",
                       "MAX_UPLOAD_BYTES=20000000",
                       "pickRecordMime", "audio/webm;codecs=opus",
                       "audio/mp4", "voice-note.",
                       "recordedFile", "!!recordedFile",
                       "Stop the recording first",
                       "Microphone permission was denied",
                       "isn't supported in this",
                       "No microphone was found",
                       "over the 20 MB upload",
                       "preview it, then Send",
                       "clearRecording()"):
            self.assertIn(marker, _CONSOLE_PAGE)
        self.assertNotIn(SECRET, _CONSOLE_PAGE)
        self.assertNotIn("?token=", _CONSOLE_PAGE)

    @unittest.skipUnless(shutil.which("node"), "node not available")
    def test_both_ui_scripts_parse(self):
        scripts = {
            "app.js": JS,
            "console.js": re.search(
                r"<script>(.*)</script>", _CONSOLE_PAGE, re.S).group(1),
        }
        for name, source in scripts.items():
            proc = subprocess.run(
                ["node", "--check", "-"], input=source,
                capture_output=True, text=True, timeout=30)
            self.assertEqual(proc.returncode, 0,
                             f"{name}: {proc.stderr[:400]}")


if __name__ == "__main__":
    unittest.main()
