"""Devon web framing door coherence (consol30).

Before: the handler spoke HTTP/1.0, so every
poll (parts/typing/transcript) paid a fresh
TCP connection + thread and keep-alive was
silently ignored, unadvertised. Body framing
was trusted loosely: duplicate Content-Length
first-wins, ``1_3``/``+13`` parsed as lengths,
a 5000-digit length answered "empty body",
chunked bodies answered the same, duplicate
Host/token headers first-wins (local,evil and
good,bad both passed), and absolute-form
targets naming a foreign authority were
served as local. Enabling reuse without a
framing law would let an unread refused body
be parsed as the next request (desync /
smuggle), and the stdlib 100-continue would
invite an unauthenticated upload before the
token check.
After: HTTP/1.1 keep-alive with a framing law
-- ambiguous duplicate headers, absolute-form
targets, Transfer-Encoding and non-digit
Content-Length refuse named and close;
refusals with an unread body close instead of
desyncing; 100-continue is only sent after
auth + bound pass. Landed != live.
"""
import socket
import tempfile
import time
import unittest

from nomorals.social.chat.web import WebAdapter


class FramingDoorTests(unittest.TestCase):
    def _started(self, token="sekret"):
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
        return out

    @staticmethod
    def _statuses(out):
        return [line.split(b" ")[1]
                for line in out.split(b"\r\n")
                if line.startswith(b"HTTP/")]

    def test_keep_alive_reuse_and_no_desync(self):
        adapter = self._started()
        # Two sequential polls share one connection.
        sock = socket.create_connection(
            ("127.0.0.1", adapter.port), timeout=5)
        sock.settimeout(2)
        self.addCleanup(sock.close)
        for last in (False, True):
            sock.sendall(
                b"GET /health HTTP/1.1\r\n"
                b"Host: 127.0.0.1\r\n"
                + (b"Connection: close\r\n"
                   if last else b"")
                + b"\r\n")
            out = b""
            while b"\r\n\r\n" not in out or \
                    not out.endswith(b"}"):
                chunk = sock.recv(65536)
                self.assertTrue(chunk)
                out += chunk
            self.assertTrue(
                out.startswith(b"HTTP/1.1 200"), out)
        # A refused body is never parsed as the
        # next request: 403 + Connection: close,
        # pipelined request not served.
        body = b'{"text":"hi"}'
        out = self._raw(
            adapter,
            b"POST /console/message HTTP/1.1\r\n"
            b"Host: 127.0.0.1\r\n"
            b"Content-Length: "
            + str(len(body)).encode() + b"\r\n\r\n"
            + body
            + b"GET /health HTTP/1.1\r\n"
            b"Host: 127.0.0.1\r\n\r\n")
        self.assertEqual(self._statuses(out), [b"403"])
        self.assertIn(b"Connection: close", out)
        # GET carrying a body: served, then close.
        out = self._raw(
            adapter,
            b"GET /health HTTP/1.1\r\n"
            b"Host: 127.0.0.1\r\n"
            b"Content-Length: 4\r\n\r\nJUNK"
            b"GET /health HTTP/1.1\r\n"
            b"Host: 127.0.0.1\r\n\r\n")
        self.assertEqual(self._statuses(out), [b"200"])
        self.assertIn(b"Connection: close", out)

    def test_ambiguous_framing_refused_named(self):
        adapter = self._started()
        body = b'{"text":"hi"}'
        cases = [
            # chunked: named, not "empty body"
            (b"POST /console/message HTTP/1.1\r\n"
             b"Host: 127.0.0.1\r\n"
             b"X-Console-Token: sekret\r\n"
             b"Transfer-Encoding: chunked\r\n\r\n"
             b"d\r\n" + body + b"\r\n0\r\n\r\n",
             b"400", b"transfer_encoding"),
            # duplicate Content-Length
            (b"POST /console/message HTTP/1.1\r\n"
             b"Host: 127.0.0.1\r\n"
             b"X-Console-Token: sekret\r\n"
             b"Content-Length: 2\r\n"
             b"Content-Length: 13\r\n\r\n" + body,
             b"400", b"ambiguous"),
            # underscore length is not a length
            (b"POST /console/message HTTP/1.1\r\n"
             b"Host: 127.0.0.1\r\n"
             b"X-Console-Token: sekret\r\n"
             b"Content-Length: 1_3\r\n\r\n" + body,
             b"400", b"content_length"),
            # huge-digit length is oversized
            (b"POST /console/message HTTP/1.1\r\n"
             b"Host: 127.0.0.1\r\n"
             b"X-Console-Token: sekret\r\n"
             b"Content-Length: " + b"9" * 5000
             + b"\r\n\r\n{}",
             b"413", b"body_too_large"),
            # duplicate Host, evil second
            (b"GET /health HTTP/1.1\r\n"
             b"Host: 127.0.0.1\r\n"
             b"Host: evil.example\r\n\r\n",
             b"400", b"ambiguous"),
            # duplicate token, bad second
            (b"GET /console/transcript HTTP/1.1\r\n"
             b"Host: 127.0.0.1\r\n"
             b"X-Console-Token: sekret\r\n"
             b"X-Console-Token: wrong\r\n\r\n",
             b"400", b"ambiguous"),
            # absolute-form foreign authority
            (b"GET http://evil.example"
             b"/console/transcript HTTP/1.1\r\n"
             b"Host: 127.0.0.1\r\n"
             b"X-Console-Token: sekret\r\n\r\n",
             b"400", b"absolute"),
        ]
        for data, status, code in cases:
            out = self._raw(adapter, data)
            self.assertEqual(
                self._statuses(out), [status], out)
            self.assertIn(code, out)
            self.assertIn(b"Connection: close", out)

    def test_expect_continue_after_auth_only(self):
        adapter = self._started()
        body = b'{"text":"hi"}'
        # Bad token: final 403 first, no 100 invite.
        sock = socket.create_connection(
            ("127.0.0.1", adapter.port), timeout=5)
        sock.settimeout(2)
        self.addCleanup(sock.close)
        sock.sendall(
            b"POST /console/message HTTP/1.1\r\n"
            b"Host: 127.0.0.1\r\n"
            b"X-Console-Token: wrong\r\n"
            b"Expect: 100-continue\r\n"
            b"Content-Length: 1000000\r\n\r\n")
        first = sock.recv(65536)
        self.assertTrue(
            first.startswith(b"HTTP/1.1 403"), first)
        sock.close()
        # Good token: 100, then body, then 200.
        sock = socket.create_connection(
            ("127.0.0.1", adapter.port), timeout=5)
        sock.settimeout(2)
        self.addCleanup(sock.close)
        sock.sendall(
            b"POST /console/message HTTP/1.1\r\n"
            b"Host: 127.0.0.1\r\n"
            b"X-Console-Token: sekret\r\n"
            b"Expect: 100-continue\r\n"
            b"Content-Length: "
            + str(len(body)).encode() + b"\r\n\r\n")
        first = sock.recv(65536)
        self.assertTrue(
            first.startswith(b"HTTP/1.1 100"), first)
        sock.sendall(body)
        out = b""
        while not out.endswith(b"}"):
            chunk = sock.recv(65536)
            self.assertTrue(chunk)
            out += chunk
        self.assertIn(b"HTTP/1.1 200", out)


if __name__ == "__main__":
    unittest.main()
