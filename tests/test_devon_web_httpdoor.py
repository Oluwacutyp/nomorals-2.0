"""Devon web HTTP-door coherence (consol27).

Before: anything outside GET/POST fell into
the stdlib HTML error surface -- PUT/DELETE/
PATCH/HEAD/OPTIONS/TRACE/CONNECT answered 501
text/html echoing the attacker's method token,
garbage request lines 400 HTML, bad versions
505, huge headers 431 -- and every response,
valid ones included, advertised
``Server: BaseHTTP/0.6 Python/x.y.z``. Worse,
the handler had no socket timeout: 30
partial-header (slowloris) connections held 30
handler threads indefinitely, a trickling body
held its thread too, and every abrupt close
dumped a full socketserver traceback to stderr.
After: protocol errors answer the same JSON
refusal shape as every other door, generically
(no echoed token), the Server header names no
runtime, idle connections time out, and
timeout/reset closes log quietly. Valid traffic
unchanged. Landed != live.
"""
import json
import socket
import tempfile
import time
import unittest

from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import WebAdapter


class HttpDoorTests(unittest.TestCase):
    def _started(self):
        tmp = tempfile.mkdtemp()
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token="",
            transcript_dir=tmp)
        seen = []

        def handler(message):
            seen.append(message)
            adapter.send(message.chat, "reply")

        self.assertTrue(adapter.start(handler))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline \
                and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        return adapter, seen

    def _raw(self, adapter, data, wait=2.0):
        sock = socket.create_connection(
            ("127.0.0.1", adapter.port), timeout=5)
        sock.sendall(data)
        sock.settimeout(wait)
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
        return out

    def test_protocol_errors_are_json_generic(self):
        adapter, _seen = self._started()
        cases = [
            b"PUT /console/message HTTP/1.1\r\n"
            b"Host: x\r\nContent-Length: 2\r\n\r\n{}",
            b"DELETE /console/message HTTP/1.1\r\n"
            b"Host: x\r\n\r\n",
            b"PATCH /console/message HTTP/1.1\r\n"
            b"Host: x\r\n\r\n",
            b"OPTIONS /console/message HTTP/1.1\r\n"
            b"Host: x\r\n\r\n",
            b"TRACE /console/message HTTP/1.1\r\n"
            b"Host: x\r\n\r\n",
            b"CONNECT evil.example:443 HTTP/1.1\r\n"
            b"Host: evil.example\r\n\r\n",
            b"<script>alert(1)</script> /health "
            b"HTTP/1.1\r\nHost: x\r\n\r\n",
            b"GARBAGE\r\n\r\n",
            b"GET /health HTTP/9.9\r\nHost: x\r\n\r\n",
            b"GET /health HTTP/1.1\r\nHost: x\r\n"
            b"X-Big: " + b"A" * 200000 + b"\r\n\r\n",
        ]
        for data in cases:
            out = self._raw(adapter, data)
            head, _, body = out.partition(b"\r\n\r\n")
            self.assertTrue(
                head.startswith(b"HTTP/"), data[:40])
            self.assertIn(
                b"Content-Type: application/json",
                head, data[:40])
            self.assertNotIn(b"<html", out.lower())
            self.assertNotIn(b"alert(1)", out)
            self.assertNotIn(b"Python/", head)
            self.assertNotIn(b"BaseHTTP", head)
            payload = json.loads(body)
            self.assertFalse(payload["ok"], data[:40])

    def test_head_and_valid_traffic(self):
        adapter, seen = self._started()
        out = self._raw(
            adapter,
            b"HEAD /console HTTP/1.1\r\n"
            b"Host: x\r\n\r\n")
        head, _, body = out.partition(b"\r\n\r\n")
        self.assertIn(b"501", head.split(b"\r\n")[0])
        self.assertIn(
            b"Content-Type: application/json", head)
        self.assertEqual(body, b"")
        out = self._raw(
            adapter,
            b"GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            b"Connection: close\r\n\r\n")
        head, _, body = out.partition(b"\r\n\r\n")
        self.assertIn(b"200", head.split(b"\r\n")[0])
        self.assertNotIn(b"Python/", head)
        self.assertNotIn(b"BaseHTTP", head)
        self.assertTrue(json.loads(body)["ok"])
        msg = b'{"text":"hi"}'
        out = self._raw(
            adapter,
            b"POST /console/message HTTP/1.1\r\n"
            b"Host: 127.0.0.1\r\nContent-Length: %d\r\n"
            b"Connection: close\r\n\r\n" % len(msg)
            + msg)
        self.assertIn(b"200", out.split(b"\r\n")[0])
        self.assertEqual(len(seen), 1)

    def test_idle_connection_times_out(self):
        old = web_mod._ConsoleHandler.timeout
        self.assertIsNotNone(old)
        self.assertLessEqual(old, 60)
        web_mod._ConsoleHandler.timeout = 1
        try:
            adapter, _seen = self._started()
            for partial in (
                    b"GET /health HTTP/1.1\r\n"
                    b"Host: x\r\nX-Slow: ",
                    b"POST /console/message HTTP/1.1\r\n"
                    b"Host: x\r\n"
                    b"Content-Length: 100\r\n\r\n"
                    b'{"text":'):
                sock = socket.create_connection(
                    ("127.0.0.1", adapter.port),
                    timeout=5)
                sock.sendall(partial)
                sock.settimeout(4)
                started = time.monotonic()
                try:
                    while sock.recv(65536):
                        pass
                except ConnectionError:
                    pass
                except socket.timeout:
                    self.fail(
                        "idle connection not closed "
                        "by the server")
                self.assertLess(
                    time.monotonic() - started, 4)
                sock.close()
        finally:
            web_mod._ConsoleHandler.timeout = old


if __name__ == "__main__":
    unittest.main()
