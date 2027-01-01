"""Devon web clear-everywhere race honesty (audit16).

Before: clear-everywhere answered 200 and purged the synced
transcript + reply parts (audit11), but work already in
flight overtook it:

- A send still decoding/storing attachments when another
  device cleared recorded and delivered to Devon after the
  clear succeeded - the cleared conversation came back on
  every device, with no word to either side.
- Devon replying to a send recorded before the clear (the
  handler was still running) captured the reply after the
  purge, resurrecting cleared words in the transcript and
  the parts log. Same for a scheduled send firing when the
  clear landed.

After: the send captures the transcript epoch at intake and
re-checks it at claim time - a clear landing in the window
wins (409 transcript_cleared, nothing recorded/delivered,
stored copies dropped; the UIs land it undelivered with the
reason and a deliberate resend under the same client_id
works). Delivery runs under the epoch it started in: reply
parts captured after a clear bumped the epoch are dropped
(transcript, parts log, and media bytes), never resurrecting
cleared words. Sends and replies that start after the clear
are untouched.
"""
import base64
import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

from nomorals.social.chat.web import WebAdapter

SECRET = "audit16-secret"
PNG = b"\x89PNG\r\n\x1a\nfake-png-bytes"


def _http(url, body):
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(), method="POST",
        headers={"Content-Type": "application/json",
                 "X-Console-Token": SECRET})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


class ClearRaceTests(unittest.TestCase):
    def _started(self, tmp, handler=None):
        adapter = WebAdapter(host="127.0.0.1", port=0,
                             token=SECRET, media_dir=tmp)
        self.seen = []
        self.adapter = adapter

        def default(message):
            self.seen.append(message)

        self.assertTrue(adapter.start(handler or default))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        return adapter

    def _post(self, adapter, path, body):
        return _http(
            f"http://127.0.0.1:{adapter.port}{path}", body)

    def _texts(self, adapter):
        return [e["text"] for e in adapter._transcript]

    def test_clear_mid_upload_wins_and_resend_works(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(tmp)
            entered = threading.Event()
            release = threading.Event()
            real = adapter.register_upload
            calls = []

            def blocking(*args, **kwargs):
                calls.append(1)
                if len(calls) == 1:
                    entered.set()
                    release.wait(10)
                return real(*args, **kwargs)

            adapter.register_upload = blocking
            body = {
                "text": "with pic", "session_id": "tab-1",
                "client_id": "c-clear1",
                "attachments": [{
                    "name": "pic.png", "mime": "image/png",
                    "data_b64": base64.b64encode(
                        PNG).decode()}]}
            results = {}

            def send():
                results["r"] = self._post(
                    adapter, "/console/message", body)

            thread = threading.Thread(target=send)
            thread.start()
            self.assertTrue(entered.wait(5))
            status, cleared = self._post(
                adapter, "/console/transcript/clear", {})
            self.assertEqual(status, 200)
            release.set()
            thread.join(10)
            status, reply = results["r"]
            self.assertEqual(status, 409)
            self.assertEqual(reply["code"],
                             "transcript_cleared")
            self.assertEqual(self.seen, [])
            self.assertEqual(self._texts(adapter), [])
            self.assertEqual(adapter._media, {})
            # A deliberate resend after the clear, same
            # client_id, is new activity and lands.
            status, reply = self._post(
                adapter, "/console/message", body)
            self.assertEqual(status, 200)
            self.assertEqual(len(self.seen), 1)
            self.assertEqual(self._texts(adapter),
                             ["with pic"])

    def test_reply_after_clear_mid_delivery_dropped(self):
        with tempfile.TemporaryDirectory() as tmp:
            holder = {}

            def handler(message):
                self.seen.append(message)
                adapter = holder["adapter"]
                adapter.clear_transcript()
                adapter.send(adapter.chat,
                             "reply after clear")

            adapter = self._started(tmp, handler)
            holder["adapter"] = adapter
            status, _reply = self._post(
                adapter, "/console/message",
                {"text": "hello", "session_id": "tab-1",
                 "client_id": "c-clear2"})
            self.assertEqual(status, 200)
            self.assertEqual(len(self.seen), 1)
            self.assertEqual(self._texts(adapter), [])
            parts, dropped = adapter.drain_parts(
                adapter.chat.key, "tab-1")
            self.assertEqual(parts, [])
            self.assertEqual(dropped, 0)

    def test_scheduled_reply_after_clear_dropped(self):
        with tempfile.TemporaryDirectory() as tmp:
            holder = {}

            def handler(message):
                self.seen.append(message)
                adapter = holder["adapter"]
                adapter.clear_transcript()
                adapter.send(adapter.chat,
                             "scheduled reply after clear")

            adapter = self._started(tmp, handler)
            holder["adapter"] = adapter
            send_at = time.time() + 3600
            status, held = self._post(
                adapter, "/console/scheduled",
                {"text": "later", "send_at": send_at})
            self.assertEqual(status, 200)
            self.assertEqual(
                adapter.fire_due_scheduled(
                    now=send_at + 1), 1)
            self.assertEqual(len(self.seen), 1)
            self.assertEqual(self._texts(adapter), [])
            parts, _dropped = adapter.drain_parts(
                adapter.chat.key, "")
            self.assertEqual(parts, [])

    def test_send_and_reply_after_clear_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            holder = {}

            def handler(message):
                self.seen.append(message)
                adapter = holder["adapter"]
                adapter.send(adapter.chat, "fresh reply")

            adapter = self._started(tmp, handler)
            holder["adapter"] = adapter
            status, _ = self._post(
                adapter, "/console/message",
                {"text": "before", "session_id": "tab-1",
                 "client_id": "c-clear3"})
            self.assertEqual(status, 200)
            status, _ = self._post(
                adapter, "/console/transcript/clear", {})
            self.assertEqual(status, 200)
            self.assertEqual(self._texts(adapter), [])
            status, _ = self._post(
                adapter, "/console/message",
                {"text": "after", "session_id": "tab-1",
                 "client_id": "c-clear4"})
            self.assertEqual(status, 200)
            self.assertEqual(self._texts(adapter),
                             ["after", "fresh reply"])
            parts, _dropped = adapter.drain_parts(
                adapter.chat.key, "tab-1")
            self.assertIn("fresh reply", parts)


if __name__ == "__main__":
    unittest.main()
