"""Devon endpoints — live HTTP tests on loopback.

Hermetic except for the endpoints that are network by nature
(currency, weather, wikipedia, lyrics, bible, shorten): those assert
a 200 with real data when the network answers, and tolerate a 502/503
when it does not, so the suite stays green offline. Everything else
runs locally: chat via the offline mock (DEVON_ENDPOINTS_ALLOW_MOCK=1),
image ops via Pillow, video via the local motion renderer.
"""

from __future__ import annotations

import base64
import http.client
import importlib.util
import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from nomorals.api.devon_endpoints import Config, convert_units, serve

HAS_QRCODE = importlib.util.find_spec("qrcode") is not None
# Decode rides pyzbar/zbar through the vision organ; without it the
# endpoint honestly 503s, so the round trip needs both halves.
HAS_QR_DECODE = HAS_QRCODE and importlib.util.find_spec("pyzbar") is not None


def _png_bytes(color=(200, 30, 30), size=(400, 300)):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", size, color)
    ImageDraw.Draw(im).text((20, 20), "HELLO DEVON", fill=(255, 255, 255))
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


class DevonEndpointsTest(unittest.TestCase):
    def setUp(self):
        # Hermetic: image jobs must fail honestly naming the missing
        # rung, never download multi-GB checkpoints mid-suite.
        os.environ["NM_IMGGEN_NO_PROVISION"] = "1"
        self._tmp = tempfile.TemporaryDirectory()
        config = Config(host="127.0.0.1", port=0,
                        home=Path(self._tmp.name), allow_mock=True)
        self.server = serve(config)
        self.port = self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self._tmp.cleanup()

    # -- plumbing ------------------------------------------------------

    def call(self, method, path, body=None, raw=None, ctype="application/json"):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=120)
        data = raw
        headers = {}
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = ctype
        elif raw is not None:
            headers["Content-Type"] = ctype
        conn.request(method, path, body=data, headers=headers)
        resp = conn.getresponse()
        payload = resp.read()
        conn.close()
        return resp.status, resp.getheader("Content-Type", ""), payload

    def call_json(self, method, path, body=None, **kw):
        status, ctype, payload = self.call(method, path, body=body, **kw)
        try:
            return status, json.loads(payload.decode())
        except Exception:
            return status, {"_raw": payload[:200]}

    def poll_job(self, job_id, timeout=240.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            status, job = self.call_json("GET", f"/v1/jobs/{job_id}")
            self.assertEqual(status, 200)
            if job.get("status") in ("completed", "failed", "cancelled"):
                return job
            time.sleep(5)
        self.fail(f"job {job_id} did not finish in {timeout}s: {job}")

    # -- surface ---------------------------------------------------------

    def test_index_health_models(self):
        status, body = self.call_json("GET", "/")
        self.assertEqual(status, 200)
        self.assertEqual(body["service"], "devon-endpoints")
        self.assertTrue(any(r["path"] == "/v1/chat/completions"
                            for r in body["routes"]))
        status, body = self.call_json("GET", "/health")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        status, body = self.call_json("GET", "/v1/models")
        self.assertEqual(status, 200)
        self.assertTrue(any(m["id"] == "devon" for m in body["data"]))

    def test_unknown_route_and_bad_chat(self):
        status, body = self.call_json("GET", "/v1/nope")
        self.assertEqual(status, 404)
        self.assertEqual(body["error"]["code"], "not_found")
        status, body = self.call_json("POST", "/v1/chat/completions", {})
        self.assertEqual(status, 400)
        self.assertEqual(body["error"]["code"], "bad_messages")

    def test_chat_mock_and_stream(self):
        status, body = self.call_json("POST", "/v1/chat/completions", {
            "messages": [{"role": "user", "content": "say hello"}],
            "max_tokens": 64})
        self.assertEqual(status, 200)
        self.assertEqual(body["object"], "chat.completion")
        self.assertTrue(body["choices"][0]["message"]["content"])
        # The mock is labelled as the mock, with the real providers'
        # failures named — never mistaken for a real model.
        self.assertEqual(body["devon"]["provider"], "mock")
        self.assertTrue(body["devon"]["degraded"])
        status, ctype, payload = self.call("POST", "/v1/chat/completions", {
            "messages": [{"role": "user", "content": "hi"}],
            "stream": True, "max_tokens": 32})
        self.assertEqual(status, 200)
        self.assertIn("text/event-stream", ctype)
        self.assertIn(b"data: [DONE]", payload)

    def test_embeddings(self):
        status, body = self.call_json("POST", "/v1/embeddings",
                                      {"input": "hello world"})
        self.assertEqual(status, 200)
        self.assertEqual(len(body["data"]), 1)
        self.assertTrue(len(body["data"][0]["embedding"]) > 0)

    def test_translate_mock(self):
        status, body = self.call_json("POST", "/v1/devon/translate", {
            "text": "Hello", "target": "fr"})
        self.assertEqual(status, 200)
        self.assertEqual(body["target"], "fr")
        self.assertTrue(body["translation"])

    # -- images ----------------------------------------------------------

    def test_images_edits_json_and_ops(self):
        img_b64 = base64.b64encode(_png_bytes()).decode()
        status, body = self.call_json("POST", "/v1/images/edits", {
            "image_b64": img_b64, "prompt": "filter grayscale"})
        self.assertEqual(status, 200)
        raw = base64.b64decode(body["data"][0]["b64_json"])
        from PIL import Image
        im = Image.open(io.BytesIO(raw))
        self.assertEqual(im.size, (400, 300))
        status, body = self.call_json("POST", "/v1/images/edits", {
            "image_b64": img_b64,
            "ops": [{"op": "resize", "width": 100, "height": 100}]})
        self.assertEqual(status, 200)
        raw = base64.b64decode(body["data"][0]["b64_json"])
        im = Image.open(io.BytesIO(raw))
        # resize fits inside the box, preserving aspect: 400x300 -> 100x75
        self.assertEqual(im.size, (100, 75))
        status, body = self.call_json("POST", "/v1/images/edits", {
            "image_b64": img_b64, "prompt": ""})
        self.assertEqual(status, 400)

    def test_sticker_and_meme(self):
        img_b64 = base64.b64encode(_png_bytes()).decode()
        status, ctype, payload = self.call("POST", "/v1/devon/sticker",
                                           {"image_b64": img_b64})
        self.assertEqual(status, 200)
        self.assertIn("webp", ctype)
        from PIL import Image
        im = Image.open(io.BytesIO(payload))
        self.assertEqual(im.size, (512, 512))
        status, ctype, payload = self.call("POST", "/v1/devon/meme", {
            "image_b64": img_b64, "top": "TOP", "bottom": "BOTTOM"})
        self.assertEqual(status, 200)
        self.assertIn("png", ctype)
        im = Image.open(io.BytesIO(payload))
        self.assertEqual(im.size, (400, 300))

    @unittest.skipUnless(HAS_QR_DECODE, "qrcode/pyzbar not installed")
    def test_qr_round_trip(self):
        status, ctype, payload = self.call("POST", "/v1/devon/qr",
                                           {"text": "https://example.com"})
        self.assertEqual(status, 200)
        self.assertIn("png", ctype)
        img_b64 = base64.b64encode(payload).decode()
        status, body = self.call_json("POST", "/v1/devon/qr/decode",
                                      {"image_b64": img_b64})
        self.assertEqual(status, 200)
        self.assertTrue(any(c["data"] == "https://example.com"
                            for c in body["codes"]))

    def test_ocr_and_removebg_honest_when_missing(self):
        # Either the tool is installed and works, or the endpoint says
        # exactly what is missing — never a fake transcription/cutout.
        img_b64 = base64.b64encode(_png_bytes()).decode()
        status, body = self.call_json("POST", "/v1/devon/ocr",
                                      {"image_b64": img_b64})
        self.assertIn(status, (200, 503))
        if status == 503:
            self.assertEqual(body["error"]["code"], "ocr_unavailable")
        status, _ctype, _payload = self.call("POST", "/v1/devon/removebg",
                                             {"image_b64": img_b64})
        self.assertIn(status, (200, 503))

    # -- utilities --------------------------------------------------------

    def test_units_exact(self):
        self.assertAlmostEqual(convert_units(5, "km", "mi"), 3.10685596, 5)
        self.assertAlmostEqual(convert_units(100, "c", "f"), 212.0)
        self.assertAlmostEqual(convert_units(1, "kg", "lb"), 2.20462262, 5)
        with self.assertRaises(ValueError):
            convert_units(1, "km", "kg")
        status, body = self.call_json("POST", "/v1/devon/units/convert", {
            "value": 5, "from": "km", "to": "mi"})
        self.assertEqual(status, 200)
        self.assertAlmostEqual(body["converted"], 3.10685596, 5)

    def test_currency_live_or_honest(self):
        status, body = self.call_json("POST", "/v1/devon/currency/convert", {
            "amount": 100, "from": "USD", "to": "NGN"})
        self.assertIn(status, (200, 502, 503))
        if status == 200:
            self.assertAlmostEqual(body["converted"],
                                   100 * body["rate"], places=2)
            self.assertGreater(body["rate"], 100)  # NGN per USD, sane range

    def test_network_utilities_live_or_honest(self):
        for path in ("/v1/devon/weather?place=Lagos",
                     "/v1/devon/wikipedia?q=Nigeria",
                     "/v1/devon/lyrics?title=Hello&artist=Adele",
                     "/v1/devon/bible?ref=John+3:16"):
            status, body = self.call_json("GET", path)
            self.assertIn(status, (200, 502, 503), path)
        status, body = self.call_json("POST", "/v1/devon/shorten",
                                      {"url": "https://example.com/x"})
        self.assertIn(status, (200, 502, 503))
        if status == 200:
            self.assertTrue(body["short"].startswith("http"))

    # -- async jobs ---------------------------------------------------------

    def test_video_motion_completes(self):
        status, body = self.call_json("POST", "/v1/videos", {
            "prompt": "a red ball bouncing", "model": "devon-motion",
            "seconds": 4})
        self.assertEqual(status, 202)
        job = self.poll_job(body["id"], timeout=300)
        self.assertEqual(job["status"], "completed", job.get("error"))
        status, ctype, payload = self.call(
            "GET", f"/v1/videos/{body['id']}/content")
        self.assertEqual(status, 200)
        self.assertIn("video/mp4", ctype)
        self.assertTrue(payload[:4] == b"\x00\x00\x00\x18" or
                        b"ftyp" in payload[:16])

    def test_image_generation_job_terminal(self):
        status, body = self.call_json("POST", "/v1/images/generations", {
            "prompt": "a red cat in space", "size": "256x256"})
        self.assertEqual(status, 202)
        job = self.poll_job(body["id"], timeout=300)
        # No torch/checkpoint on this box: the honest outcome is failed
        # naming the missing rung. On a provisioned box it completes.
        self.assertIn(job["status"], ("completed", "failed"))
        if job["status"] == "failed":
            self.assertEqual(job["error"]["code"], "generation_failed")

    def test_download_bad_url_fails_honestly(self):
        status, body = self.call_json("POST", "/v1/devon/download", {
            "url": "https://example.com/no-such-video.mp4"})
        self.assertEqual(status, 202)
        job = self.poll_job(body["id"], timeout=180)
        self.assertEqual(job["status"], "failed")
        self.assertEqual(job["error"]["code"], "download_failed")

    def test_weather_unreachable_is_502_not_404(self):
        # Geocode transport failure = service unreachable (502);
        # only an answered no-match is place_not_found (404).
        from unittest import mock

        from nomorals.agents import weather as wx
        with mock.patch.object(
                wx, "geocode",
                side_effect=wx.GeocodeUnavailable("down")):
            status, body = self.call_json(
                "GET", "/v1/devon/weather?place=Lagos")
        self.assertEqual(status, 502)
        self.assertEqual(body["error"]["code"], "weather_failed")
        with mock.patch.object(wx, "geocode", return_value=None):
            status, body = self.call_json(
                "GET", "/v1/devon/weather?place=Nowheresville")
        self.assertEqual(status, 404)
        self.assertEqual(body["error"]["code"], "place_not_found")

    def test_download_without_ytdlp_still_queues_job(self):
        # The downloader is a fallback chain; yt-dlp absence must
        # not 503 the endpoint before the chain runs. Hermetic:
        # the chain itself is doubled to an honest failure report.
        from types import SimpleNamespace
        from unittest import mock

        from nomorals.media import downloader as dl_mod
        report = SimpleNamespace(ok=False, error="all rungs failed")
        with mock.patch.object(
                dl_mod.MediaDownloader, "download",
                return_value=report):
            status, body = self.call_json(
                "POST", "/v1/devon/download",
                {"url": "https://example.com/no-such-video.mp4"})
            self.assertEqual(status, 202)
            job = self.poll_job(body["id"], timeout=60)
        self.assertEqual(job["status"], "failed")
        self.assertEqual(job["error"]["code"], "download_failed")

    def test_jobs_list(self):
        status, body = self.call_json("GET", "/v1/jobs?limit=5")
        self.assertEqual(status, 200)
        self.assertEqual(body["object"], "list")

    # -- endpoint-backends routing (documented-gaps round) --------------
    #
    # TTS / STT / removebg used to hand-roll their own native-only paths
    # (503 when the binary was absent, even with a usable key).  They now
    # go through nomorals.core.endpoint_backends.call().  These tests pin
    # the routing by patching that one call: the endpoint must deliver
    # whatever the backends module returns, and must 503 with the same
    # code when the backends module says neither path can run.

    def test_tts_routes_through_endpoint_backends(self):
        from unittest import mock

        from nomorals.core import endpoint_backends as eb

        seen = {}

        def _fake_call(capability, *args, **kwargs):
            seen["capability"] = capability
            seen["kwargs"] = kwargs
            return b"FAKE-MP3-BYTES", None

        with mock.patch.object(eb, "call", side_effect=_fake_call):
            status, ctype, payload = self.call(
                "POST", "/v1/audio/speech", {"input": "hello there"})
        self.assertEqual(status, 200)
        self.assertIn("audio/mpeg", ctype)
        self.assertEqual(payload, b"FAKE-MP3-BYTES")
        self.assertEqual(seen["capability"], "tts")
        self.assertEqual(seen["kwargs"].get("voice"), "en-US-AriaNeural")

    def test_stt_routes_through_endpoint_backends(self):
        from unittest import mock

        from nomorals.core import endpoint_backends as eb

        seen = {}

        def _fake_call(capability, *args, **kwargs):
            seen["capability"] = capability
            return "hello world", None

        boundary = "----devontest"
        body = (f"--{boundary}\r\nContent-Disposition: form-data; "
                f"name=\"file\"; filename=\"audio.wav\"\r\n"
                f"Content-Type: audio/wav\r\n\r\n").encode() + \
            b"\x00\x01\x02\x03" + f"\r\n--{boundary}--\r\n".encode()
        with mock.patch.object(eb, "call", side_effect=_fake_call):
            status, payload = self.call_json(
                "POST", "/v1/audio/transcriptions", raw=body,
                ctype=f"multipart/form-data; boundary={boundary}")
        self.assertEqual(status, 200)
        self.assertEqual(payload, {"text": "hello world"})
        self.assertEqual(seen["capability"], "stt")

    def test_removebg_routes_through_endpoint_backends(self):
        from unittest import mock

        from nomorals.core import endpoint_backends as eb

        seen = {}

        def _fake_call(capability, *args, **kwargs):
            seen["capability"] = capability
            self.assertEqual(args[0], _png_bytes())
            return _png_bytes(), None

        img_b64 = base64.b64encode(_png_bytes()).decode()
        with mock.patch.object(eb, "call", side_effect=_fake_call):
            status, ctype, payload = self.call(
                "POST", "/v1/devon/removebg", {"image_b64": img_b64})
        self.assertEqual(status, 200)
        self.assertIn("png", ctype)
        self.assertEqual(payload, _png_bytes())
        self.assertEqual(seen["capability"], "removebg")

    def test_backend_unavailable_stays_503_with_same_code(self):
        from unittest import mock

        from nomorals.core import endpoint_backends as eb

        def _nope(*args, **kwargs):
            raise eb.BackendUnavailable("neither path can run")

        with mock.patch.object(eb, "call", side_effect=_nope):
            status, body = self.call_json(
                "POST", "/v1/audio/speech", {"input": "hello"})
        self.assertEqual(status, 503)
        self.assertEqual(body["error"]["code"], "tts_unavailable")
        with mock.patch.object(eb, "call", side_effect=_nope):
            status, body = self.call_json(
                "POST", "/v1/devon/removebg",
                {"image_b64": base64.b64encode(_png_bytes()).decode()})
        self.assertEqual(status, 503)
        self.assertEqual(body["error"]["code"], "removebg_unavailable")

    def test_dead_sora_and_openai_transcribe_rungs_are_gone(self):
        from nomorals.api.devon_endpoints import DevonEndpoints

        self.assertFalse(hasattr(DevonEndpoints, "_openai_video_job"),
                         "the retired Sora rung must be gone, not kept")
        self.assertFalse(hasattr(DevonEndpoints, "_openai_transcribe"),
                         "the hand-rolled OpenAI STT must be gone — "
                         "endpoint_backends.openai_stt owns that call now")

    def test_sora_model_video_renders_locally_with_retirement_note(self):
        status, body = self.call_json("POST", "/v1/videos", {
            "prompt": "a red ball bouncing", "model": "sora-2",
            "seconds": 1})
        self.assertEqual(status, 202)
        job = self.poll_job(body["id"], timeout=300)
        self.assertEqual(job["status"], "completed", job.get("error"))
        note = str(job.get("note") or "")
        self.assertIn("retired", note,
                      "a sora-model request must say Sora is retired")
        status, ctype, payload = self.call(
            "GET", f"/v1/videos/{body['id']}/content")
        self.assertEqual(status, 200)
        self.assertIn("video/mp4", ctype)


if __name__ == "__main__":
    unittest.main()
