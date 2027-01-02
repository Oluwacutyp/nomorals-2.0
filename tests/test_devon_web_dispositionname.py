"""Server Content-Disposition download names.

Before: the console-media proxy rebuilt the name
from the upstream ``filename="..."`` fallback only,
so a Korean/emoji photo name the adapter carried
in RFC 5987 ``filename*`` downloaded through the
bridge as ``___.png``; and both the proxy and the
``/share/`` download relayed names the download
helpers would never save -- Windows device names,
illegal characters, bidi controls hiding the real
extension, names past the filesystem byte limit
with the extension amputated. After: both
surfaces decode ``filename*`` and ride the same
download-safe + capped name logic as every other
download surface, with an ASCII fallback plus
``filename*`` carrying the real name.
"""
import http.server
import pathlib
import re
import tempfile
import threading
import types
import unittest
import urllib.parse
import urllib.request

from nomorals.api.server import (
    OWNER_PRINCIPAL, APIServer, _make_handler)
from nomorals.storage.share import ShareStore, mint_share


def _star_name(disposition):
    match = re.search(
        r"filename\*=UTF-8''([^;]+)", disposition)
    if not match:
        return None
    return urllib.parse.unquote(match.group(1))


def _fallback_name(disposition):
    match = re.search(r'filename="([^"]*)"', disposition)
    return match.group(1) if match else None


class _Upstream(http.server.BaseHTTPRequestHandler):
    disposition = ""
    mime = "application/octet-stream"

    def do_GET(self):
        body = b"bytes"
        self.send_response(200)
        self.send_header("Content-Type", self.mime)
        self.send_header(
            "Content-Disposition", self.disposition)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class DispositionNameTests(unittest.TestCase):
    def _proxy(self, disposition, mime="image/png"):
        _Upstream.disposition = disposition
        _Upstream.mime = mime
        upstream = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), _Upstream)
        thread = threading.Thread(
            target=upstream.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(upstream.shutdown)
        api = APIServer(
            types.SimpleNamespace(), token="owner-tok",
            console_origin=(
                "http://127.0.0.1:%d"
                % upstream.server_address[1]),
            console_token="console-tok")
        status, payload = api.dispatch(
            "GET", "/console/media", {}, {"id": "a" * 32},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        return payload.headers["Content-Disposition"]

    def test_proxy_keeps_real_name_and_saves_safe(self):
        star = urllib.parse.quote(
            "\uc0ac\uc9c4\U0001f4f8.png", safe="")
        disp = self._proxy(
            'inline; filename="___.png"; '
            "filename*=UTF-8''" + star)
        self.assertEqual(
            _star_name(disp), "\uc0ac\uc9c4\U0001f4f8.png")
        self.assertTrue(
            _fallback_name(disp).endswith(".png"))
        # Device / illegal / bidi upstream names must
        # not relay into a saved name.
        disp = self._proxy(
            'attachment; filename="con.txt"',
            "text/plain")
        self.assertEqual(_star_name(disp), "con_.txt")
        disp = self._proxy(
            'attachment; filename="a<b>:c|d?e*f.txt"',
            "text/plain")
        self.assertEqual(
            _star_name(disp), "a-b--c-d-e-f.txt")
        star = urllib.parse.quote(
            "invoice\u202efdp.exe", safe="")
        disp = self._proxy(
            "attachment; filename*=UTF-8''" + star,
            "application/octet-stream")
        self.assertEqual(
            _star_name(disp), "invoicefdp.exe")
        # Long name: extension survives, byte budget
        # fits the filesystem.
        star = urllib.parse.quote(
            "\u6c49" * 150 + ".pdf", safe="")
        disp = self._proxy(
            "attachment; filename*=UTF-8''" + star,
            "application/pdf")
        name = _star_name(disp)
        self.assertTrue(name.endswith(".pdf"), name)
        self.assertLessEqual(len(name.encode()), 240)

    def test_share_download_saves_safe(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = pathlib.Path(tmp.name)
        source = home / "src.bin"
        source.write_bytes(b"shared-bytes")
        context = types.SimpleNamespace(
            settings=types.SimpleNamespace(
                home=str(home)))
        api = APIServer(
            context, token="owner-tok",
            console_origin="", console_token="")
        httpd = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), _make_handler(api))
        thread = threading.Thread(
            target=httpd.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(httpd.shutdown)
        base = ("http://127.0.0.1:%d"
                % httpd.server_address[1])
        for raw, want in (
                ("con.txt", "con_.txt"),
                ("invoice\u202efdp.exe",
                 "invoicefdp.exe"),
                ("\uc0ac\uc9c4\U0001f4f8.png",
                 "\uc0ac\uc9c4\U0001f4f8.png")):
            minted = mint_share(
                ShareStore(str(home)), str(source),
                filename=raw, downloads=1)
            self.assertTrue(minted["ok"], minted)
            with urllib.request.urlopen(
                    base + minted["link"],
                    timeout=5) as resp:
                disp = resp.headers[
                    "Content-Disposition"]
                self.assertEqual(
                    resp.read(), b"shared-bytes")
            self.assertEqual(_star_name(disp), want)
            fallback = _fallback_name(disp)
            self.assertNotIn(
                fallback.split(".")[0].lower(),
                ("con", "prn", "aux", "nul"))


if __name__ == "__main__":
    unittest.main()
