"""Devon web send-claim race honesty (audit15).

Before: /console/message checked the delivered-dedupe record
and the outbox-cancel tombstone at intake, then resolved the
quote and decoded/stored attachments, and only then recorded
the entry and remembered the client_id. That window is real
(attachment decode/store), and the server is threaded:

- Two concurrent sends with the same client_id (two tabs
  flushing the outbox, a retry racing the original) both
  passed the dedupe check and both delivered to Devon -
  exactly-once broken, duplicate transcript entries.
- Cancelling the queued send from another device during
  that window answered 200, then the message delivered
  anyway.
- Deleting the quoted parent during that window still sent
  its words to Devon as the quote.

After: the send is claimed atomically just before recording,
re-checking dedupe/cancel/quote at claim time. A concurrent
duplicate waits for the claim, then answers the original
entry (its duplicate attachment bytes are dropped). A cancel
landing before the claim wins (409 outbox_cancelled, nothing
sent); one landing after the claim refuses in words. A quote
whose parent was deleted/cleared before the claim refuses
atomically, attachments included.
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

SECRET = "sendclaim-secret"
PNG = b"\x89PNG\r\n\x1a\nfake-png-bytes"


def _http(url, body):
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(), method="POST",
        headers={"Content-Type": "application/json",
                 "X-Console-Token": SECRET})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


class SendClaimRaceTests(unittest.TestCase):
    def _started(self, tmp):
        adapter = WebAdapter(host="127.0.0.1", port=0,
                             token=SECRET, transcript_dir=tmp,
                             media_dir=tmp)
        self.seen = []

        def handler(message):
            self.seen.append(message)

        self.assertTrue(adapter.start(handler))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        return adapter

    def _post(self, adapter, body):
        return _http(
            f"http://127.0.0.1:{adapter.port}/console/message",
            body)

    def _attachment_body(self, client_id, text="with pic",
                         reply_to=""):
        body = {
            "text": text, "session_id": "tab-1",
            "client_id": client_id,
            "attachments": [{
                "name": "pic.png", "mime": "image/png",
                "data_b64": base64.b64encode(PNG).decode()}]}
        if reply_to:
            body["reply_to"] = reply_to
        return body

    def _block_first_upload(self, adapter):
        """First register_upload blocks until released."""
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
        return entered, release

    def test_concurrent_duplicate_delivers_exactly_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(tmp)
            entered, release = self._block_first_upload(adapter)
            results = {}

            def send(name):
                results[name] = self._post(
                    adapter,
                    self._attachment_body("c-race1"))

            first = threading.Thread(target=send, args=("a",))
            first.start()
            self.assertTrue(entered.wait(5))
            second = threading.Thread(target=send, args=("b",))
            second.start()
            # Give the duplicate time to pass intake and
            # store its own attachment copy.
            time.sleep(0.5)
            release.set()
            first.join(10)
            second.join(10)
            self.assertEqual(len(self.seen), 1, results)
            statuses = sorted(r[0] for r in results.values())
            self.assertEqual(statuses, [200, 200], results)
            payloads = [json.loads(r[1])
                        for r in results.values()]
            self.assertEqual(
                payloads[0]["entry_id"],
                payloads[1]["entry_id"])
            self.assertEqual(
                sum(1 for p in payloads
                    if p.get("duplicate")), 1)
            entries = adapter.transcript()["entries"]
            self.assertEqual(
                [e["role"] for e in entries], ["you"])
            # The duplicate's stored attachment copy is
            # dropped, not left fetchable.
            media_ids = list(adapter._media)
            self.assertEqual(len(media_ids), 1)

    def test_cancel_during_send_wins_before_claim(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(tmp)
            entered, release = self._block_first_upload(adapter)
            results = {}

            def send():
                results["send"] = self._post(
                    adapter,
                    self._attachment_body("c-race2"))

            thread = threading.Thread(target=send)
            thread.start()
            self.assertTrue(entered.wait(5))
            status, _ = adapter.set_outbox(
                "cancel", "c-race2")
            self.assertEqual(status, 200)
            release.set()
            thread.join(10)
            status, raw = results["send"]
            self.assertEqual(status, 409, raw)
            self.assertEqual(json.loads(raw)["code"],
                             "outbox_cancelled")
            self.assertEqual(self.seen, [])
            self.assertEqual(
                adapter.transcript()["entries"], [])
            self.assertEqual(list(adapter._media), [])

    def test_cancel_after_claim_refuses_in_words(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(tmp)
            answers = {}
            real_remember = adapter.remember_delivered

            def remembering(*args, **kwargs):
                # Claim is held here: the entry is recorded
                # but the dedupe record is not yet written.
                answers["cancel"] = adapter.set_outbox(
                    "cancel", "c-race3")
                answers["register"] = adapter.set_outbox(
                    "register", "c-race3", {
                        "client_id": "c-race3",
                        "preview": "hi", "attempts": 1,
                        "queued_ts": time.time()})
                return real_remember(*args, **kwargs)

            adapter.remember_delivered = remembering
            status, raw = self._post(adapter, {
                "text": "hi", "session_id": "tab-1",
                "client_id": "c-race3"})
            self.assertEqual(status, 200, raw)
            self.assertEqual(len(self.seen), 1)
            for name in ("cancel", "register"):
                status, result = answers[name]
                self.assertEqual(status, 409, (name, result))
                self.assertIn("sending right now",
                              result["error"])

    def test_quote_parent_deleted_during_send_refuses(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(tmp)
            status, raw = self._post(adapter, {
                "text": "parent words", "session_id": "tab-1",
                "client_id": "c-parent"})
            self.assertEqual(status, 200, raw)
            parent_id = json.loads(raw)["entry_id"]
            self.seen.clear()
            entered, release = self._block_first_upload(adapter)
            results = {}

            def send():
                results["send"] = self._post(
                    adapter, self._attachment_body(
                        "c-race4", text="reply words",
                        reply_to=parent_id))

            thread = threading.Thread(target=send)
            thread.start()
            self.assertTrue(entered.wait(5))
            status, _ = adapter.delete_transcript_entry(
                parent_id)
            self.assertEqual(status, 200)
            release.set()
            thread.join(10)
            status, raw = results["send"]
            self.assertEqual(status, 400, raw)
            self.assertEqual(json.loads(raw)["code"],
                             "reply_target_deleted")
            self.assertEqual(self.seen, [])
            texts = [e["text"] for e in
                     adapter.transcript()["entries"]]
            self.assertNotIn("reply words", texts)
            self.assertEqual(list(adapter._media), [])


if __name__ == "__main__":
    unittest.main()
