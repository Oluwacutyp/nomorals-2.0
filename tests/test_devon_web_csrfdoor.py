"""Devon web cross-site door coherence (consol28).

Before: the console defaults to enabled on
127.0.0.1 with no token, and no door checked
Origin, Sec-Fetch-Site or Host -- so any website
the owner visited could drive it: a text/plain
simple POST (no preflight) injected a message
into the handler, a cross-site GET (img shape)
drained /console/parts so the owner's own poll
then saw nothing, and a DNS-rebound name
(Host/Origin evil.example) was accepted as if
local. Private JSON (transcript/parts/...) also
carried no Cache-Control, unlike the page, media
and service worker, which all say no-store.
After: API doors refuse cross-site/same-site
fetch metadata and Origin/Host mismatch, a
loopback-bound console only answers loopback
Host names, and JSON answers no-store/nosniff.
Same-origin page traffic and header-less local
clients unchanged. Landed != live.
"""
import json
import socket
import tempfile
import time
import unittest

from nomorals.social.chat.web import WebAdapter


class CsrfDoorTests(unittest.TestCase):
    def _started(self, token=""):
        tmp = tempfile.mkdtemp()
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token=token,
            transcript_dir=tmp)
        seen = []

        def handler(message):
            seen.append(message.text)
            adapter.send(message.chat, "reply")

        self.assertTrue(adapter.start(handler))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline \
                and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        return adapter, seen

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
        status = int(head.split(b" ")[1])
        return status, head, body

    def _post(self, adapter, headers=b"",
              text=b"hi"):
        msg = b'{"text":"' + text + b'"}'
        return self._raw(
            adapter,
            b"POST /console/message HTTP/1.1\r\n"
            b"Host: 127.0.0.1\r\n" + headers +
            b"Content-Length: %d\r\n"
            b"Connection: close\r\n\r\n"
            % len(msg) + msg)

    def test_cross_site_post_refused(self):
        adapter, seen = self._started()
        for headers in (
                b"Origin: https://evil.example\r\n"
                b"Content-Type: text/plain\r\n",
                b"Origin: null\r\n",
                b"Sec-Fetch-Site: cross-site\r\n",
                b"Sec-Fetch-Site: same-site\r\n"):
            status, _head, body = self._post(
                adapter, headers, b"csrf")
            self.assertEqual(status, 403, headers)
            self.assertFalse(json.loads(body)["ok"])
        self.assertEqual(seen, [])
        # Same-origin page shape and header-less
        # local clients still work.
        status, _h, _b = self._post(
            adapter,
            b"Origin: http://127.0.0.1\r\n"
            b"Sec-Fetch-Site: same-origin\r\n"
            b"Content-Type: application/json\r\n",
            b"page")
        self.assertEqual(status, 200)
        status, _h, _b = self._post(adapter, b"",
                                    b"curl")
        self.assertEqual(status, 200)
        self.assertEqual(seen, ["page", "curl"])

    def test_cross_site_parts_not_drained(self):
        adapter, _seen = self._started()
        self._post(adapter, b"", b"hi")
        status, _h, body = self._raw(
            adapter,
            b"GET /console/parts HTTP/1.1\r\n"
            b"Host: 127.0.0.1\r\n"
            b"Sec-Fetch-Site: cross-site\r\n"
            b"Sec-Fetch-Dest: image\r\n"
            b"Connection: close\r\n\r\n")
        self.assertEqual(status, 403)
        self.assertFalse(json.loads(body)["ok"])
        status, head, body = self._raw(
            adapter,
            b"GET /console/parts HTTP/1.1\r\n"
            b"Host: 127.0.0.1\r\n"
            b"Connection: close\r\n\r\n")
        self.assertEqual(status, 200)
        self.assertEqual(
            json.loads(body)["parts"], ["reply"])
        self.assertIn(b"Cache-Control: no-store",
                      head)
        self.assertIn(
            b"X-Content-Type-Options: nosniff",
            head)

    def test_rebound_host_refused(self):
        adapter, seen = self._started()
        msg = b'{"text":"rebound"}'
        for host in (b"evil.example",
                     b"evil.example:8791",
                     b"127.0.0.1.evil.example",
                     b"0x7f000001"):
            status, _h, body = self._raw(
                adapter,
                b"POST /console/message HTTP/1.1\r\n"
                b"Host: " + host + b"\r\n"
                b"Origin: http://" + host + b"\r\n"
                b"Content-Length: %d\r\n"
                b"Connection: close\r\n\r\n"
                % len(msg) + msg)
            self.assertEqual(status, 403, host)
            self.assertFalse(json.loads(body)["ok"])
        self.assertEqual(seen, [])
        # Loopback spellings the page can use.
        for host in (b"localhost",
                     b"localhost:8791",
                     b"[::1]:8791",
                     b"127.1"):
            status, _h, _b = self._raw(
                adapter,
                b"GET /health HTTP/1.1\r\n"
                b"Host: " + host + b"\r\n"
                b"Connection: close\r\n\r\n")
            self.assertEqual(status, 200, host)


if __name__ == "__main__":
    unittest.main()
