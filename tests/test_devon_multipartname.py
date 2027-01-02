"""Multipart part-header names cannot inject a part.

Before: post_multipart and ComfyUI _upload_image
interpolated the field name, filename and MIME
raw into Content-Disposition/Content-Type lines,
so a quote or CRLF in any of them broke out of
the quoted parameter and injected extra headers
or a whole extra form part (the API then reads a
different filename/field than the caller sent);
a path filename also rode through whole. After:
disposition parameters are basename-only with
quotes/controls dashed, an invalid MIME falls
back to the extension guess, and the
boundary is unguessable. Ordinary names, Korean
included, and the extension survive.
"""
import json
import pathlib
import tempfile
import unittest

from nomorals.core.http import HttpClient

try:
    from nomorals.media_edit import comfy as comfy_mod
except ModuleNotFoundError:  # minimal closure: stub sibling modules
    import importlib
    import sys
    import types

    pkg = types.ModuleType("nomorals.media_edit")
    pkg.__path__ = [str(pathlib.Path(__file__).resolve().parents[1]
                        / "nomorals" / "media_edit")]
    sys.modules["nomorals.media_edit"] = pkg
    gen = types.ModuleType("nomorals.media_edit.generate")

    class _Err(Exception):
        def __init__(self, msg, kind=None):
            super().__init__(msg)
            self.kind = kind

    gen._TERMINAL_STATES = frozenset()
    gen.CONTRACT_OPS = ()
    gen.Estimate = gen.JobRef = gen.JobStatus = gen.ModelInfo = object
    gen.GenerativeBackend = object
    gen.GenerativeEditError = _Err
    gen._as_mask = lambda x: x
    gen.contract_error_kind = lambda x: None
    sys.modules[gen.__name__] = gen
    img = types.ModuleType("nomorals.media_edit.images")
    img.load_image = lambda x: x
    sys.modules[img.__name__] = img
    comfy_mod = importlib.import_module("nomorals.media_edit.comfy")

EVIL = 'a"b\r\nContent-Disposition: form-data; name="x"\r\n\r\npwned.mp3'


def _capture_http(fields, files):
    client = HttpClient.__new__(HttpClient)
    seen = {}

    def fake_request(method, url, data=None, headers=None, **kw):
        seen["body"] = data
        seen["headers"] = headers
        return None

    client.request = fake_request
    client.post_multipart("https://example.invalid/up",
                          fields=fields, files=files)
    return seen


class MultipartNameTest(unittest.TestCase):
    def test_http_part_headers_cannot_inject(self):
        with tempfile.TemporaryDirectory() as td:
            p = pathlib.Path(td) / "clip.bin"
            p.write_bytes(b"BYTES")
            seen = _capture_http(
                {'k"\r\nInjected: 1': "v"},
                [('file"\r\nInjected: 2', str(p),
                  "audio/mpeg\r\nInjected: 3", EVIL)])
        body = seen["body"].decode("utf-8")
        self.assertNotIn("\r\nInjected:", body)
        self.assertNotIn('name="x"', body)
        self.assertEqual(body.count("Content-Disposition:"), 2)
        self.assertIn(".mp3\"", body)
        # invalid MIME falls back to the extension guess, never raw
        self.assertIn("Content-Type: audio/mpeg", body)
        boundary = seen["headers"]["Content-Type"].split("boundary=")[1]
        self.assertGreaterEqual(len(boundary), 32)

    def test_http_ordinary_and_path_names(self):
        with tempfile.TemporaryDirectory() as td:
            p = pathlib.Path(td) / "clip.bin"
            p.write_bytes(b"BYTES")
            seen = _capture_http(
                {"model": "whisper"},
                [("file", str(p), "audio/mpeg",
                  "../../\ud55c\uad6d\uc5b4 \ub179\uc74c.mp3")])
        body = seen["body"].decode("utf-8")
        self.assertIn('filename="\ud55c\uad6d\uc5b4 \ub179\uc74c.mp3"', body)
        self.assertNotIn("../", body)
        self.assertIn("Content-Type: audio/mpeg", body)

    def test_comfy_filename_cannot_inject(self):
        backend = comfy_mod.ComfyUIBackend.__new__(
            comfy_mod.ComfyUIBackend)
        seen = {}
        orig = comfy_mod._pil_to_png_bytes
        comfy_mod._pil_to_png_bytes = lambda image: b"PNG"
        try:
            def fake_request(method, path, payload=None,
                             content_type=None):
                seen["body"] = payload
                return 200, json.dumps({"name": "ok.png"}).encode(), ""
            backend._request = fake_request
            backend._upload_image(object(), EVIL.replace(".mp3", ".png"))
        finally:
            comfy_mod._pil_to_png_bytes = orig
        body = seen["body"].decode("utf-8")
        self.assertNotIn('name="x"', body)
        self.assertEqual(body.count("Content-Disposition:"), 3)
        self.assertIn('.png"', body)


if __name__ == "__main__":
    unittest.main()
