"""Devon web encoding door coherence (consol29).

Before: a media file with a non-Latin-1 name
(사진📸.png -- an ordinary phone photo name)
crashed _serve_media in send_header's latin-1
encode: empty response, traceback, bytes
unfetchable forever. A console token with
non-ASCII characters could never match: the
header parser decodes bytes as latin-1 and
_authorized re-encoded utf-8, so the correct
token answered 403 (operator locked out). The
console page carried no frame-ancestors /
X-Frame-Options, so any site could iframe it
and clickjack the owner (default-src does not
cover frame-ancestors). 416 range refusals
dropped the no-store/nosniff/CSP law every
other media answer carries.
After: Content-Disposition carries an ASCII
fallback plus RFC 5987 filename* with the real
name, token compare recovers the header bytes,
page/media refuse framing, 416 answers carry
the same protective headers. Landed != live.
"""
import socket
import tempfile
import time
import unittest
import urllib.parse

from nomorals.social.chat.web import WebAdapter


class EncodingDoorTests(unittest.TestCase):
    def _started(self, token=""):
        tmp = tempfile.mkdtemp()
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token=token,
            transcript_dir=tmp, media_dir=tmp)
        self.assertTrue(adapter.start(lambda m: None))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline \
                and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        return adapter

    def _raw(self, adapter, data):
        sock = socket.create_connection(
            ("127.0.0.1", adapter.port), timeout=5)
        sock.sendall(data)
        sock.settimeout(2)
        out = b""
        try:
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                out += chunk
        except (socket.timeout, ConnectionError):
            pass
        sock.close()
        head, _, body = out.partition(b"\r\n\r\n")
        status = int(head.split(b" ")[1]) \
            if head else 0
        return status, head, body

    def test_unicode_media_name_serves(self):
        adapter = self._started()
        desc, _path = adapter.register_upload(
            b"\x89PNGdata", name="사진📸.png",
            mime="image/png", kind="image")
        status, head, body = self._raw(
            adapter,
            ("GET /console/media?id=%s HTTP/1.1\r\n"
             "Host: 127.0.0.1\r\n"
             "Connection: close\r\n\r\n"
             % desc["id"]).encode())
        self.assertEqual(status, 200)
        self.assertEqual(body, b"\x89PNGdata")
        # Real name rides RFC 5987 filename*;
        # ASCII fallback keeps the extension.
        star = urllib.parse.quote(
            "사진📸.png", safe="")
        self.assertIn(
            ("filename*=UTF-8''" + star).encode(),
            head)
        self.assertIn(b'.png"', head)
        head.decode("ascii")

    def test_unicode_token_matches(self):
        token = "tök-사진"
        adapter = self._started(token=token)
        status, _h, _b = self._raw(
            adapter,
            b"GET /console/transcript HTTP/1.1\r\n"
            b"Host: 127.0.0.1\r\n"
            b"X-Console-Token: " + token.encode()
            + b"\r\nConnection: close\r\n\r\n")
        self.assertEqual(status, 200)
        status, _h, _b = self._raw(
            adapter,
            b"GET /console/transcript HTTP/1.1\r\n"
            b"Host: 127.0.0.1\r\n"
            b"X-Console-Token: wrong\r\n"
            b"Connection: close\r\n\r\n")
        self.assertEqual(status, 403)

    def test_page_and_media_refuse_framing(self):
        adapter = self._started()
        status, head, _b = self._raw(
            adapter,
            b"GET /console HTTP/1.1\r\n"
            b"Host: 127.0.0.1\r\n"
            b"Connection: close\r\n\r\n")
        self.assertEqual(status, 200)
        self.assertIn(b"frame-ancestors 'none'", head)
        self.assertIn(b"X-Frame-Options: DENY", head)
        desc, _path = adapter.register_upload(
            b"hello", name="a.txt",
            mime="text/plain", kind="document")
        for range_header in (b"", b"Range: bytes=99-100\r\n"):
            status, head, _b = self._raw(
                adapter,
                ("GET /console/media?id=%s HTTP/1.1\r\n"
                 "Host: 127.0.0.1\r\n"
                 % desc["id"]).encode()
                + range_header
                + b"Connection: close\r\n\r\n")
            self.assertIn(status, (200, 416))
            self.assertIn(b"frame-ancestors 'none'", head)
            self.assertIn(b"X-Frame-Options: DENY", head)
            self.assertIn(b"Cache-Control: no-store", head)
            self.assertIn(
                b"X-Content-Type-Options: nosniff", head)


if __name__ == "__main__":
    unittest.main()
