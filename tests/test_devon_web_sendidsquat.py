"""Devon web send-id namespace squat at intake (consol42).

Before: POST /console/message accepted any client_id shape,
including the id of a pending scheduled send or reminder.
The scheduled/reminder id doubles as its exactly-once
delivered client_id, so the squatting send's dedupe record
made the fire tick drop the scheduled words / reminder
silently -- answered as already delivered, never sent,
never surfaced, no error anywhere. A dismissed undelivered
send's resolved tombstone likewise did not stop a stale
device resending under the original client_id, unlike the
outbox-cancel tombstone which wins at intake.

After: intake (early and at the atomic claim) refuses a
client_id that names a pending scheduled send, a pending
reminder, or a resolved undelivered tombstone, in words,
nothing sent; the scheduled message and reminder still
fire. A retry of a send that really delivered still
answers the original entry as a duplicate.
"""
import json
import tempfile
import time
import unittest
import urllib.error
import urllib.request

from nomorals.social.chat.web import WebAdapter

SECRET = "sendidsquat-secret"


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


class SendIdSquatTests(unittest.TestCase):
    def _started(self, tmp):
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token=SECRET,
            transcript_dir=tmp, media_dir=tmp)
        self.seen = []

        def handler(message):
            self.seen.append(message.text)

        self.assertTrue(adapter.start(handler))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        return adapter

    def _post(self, adapter, text, client_id):
        return _http(
            f"http://127.0.0.1:{adapter.port}/console/message",
            {"text": text, "client_id": client_id,
             "session_id": "tab-1"})

    def test_scheduled_id_squat_refused_still_fires(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._started(tmp)
            now = time.time()
            status, payload = a.schedule_message(
                "scheduled words", now + 3600, now=now)
            self.assertEqual(status, 200, payload)
            sched_id = payload["scheduled_item"]["id"]
            status, payload = self._post(
                a, "squatter", sched_id)
            self.assertEqual(status, 409, payload)
            self.assertEqual(
                payload["code"], "send_id_reserved")
            self.assertEqual(self.seen, [])
            # The sync doors cannot claim it either.
            status, _payload = a.set_outbox(
                "cancel", sched_id)
            self.assertEqual(status, 409)
            status, _payload = a.set_undelivered(
                "register", sched_id,
                {"client_id": sched_id, "text": "squatter",
                 "ts": now})
            self.assertEqual(status, 409)
            fired = a.fire_due_scheduled(now=now + 7200)
            self.assertEqual(fired, 1)
            self.assertEqual(self.seen, ["scheduled words"])
            self.assertEqual(a.list_scheduled(), [])

    def test_reminder_id_squat_refused_still_fires(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._started(tmp)
            now = time.time()
            entry = a.record_transcript(
                "devon", "remember this")
            status, payload = a.add_reminder(
                entry["id"], now + 3600, now=now)
            self.assertEqual(status, 200, payload)
            rem_id = payload["reminder"]["reminder_id"]
            status, payload = self._post(
                a, "squatter", rem_id)
            self.assertEqual(status, 409, payload)
            self.assertEqual(
                payload["code"], "send_id_reserved")
            self.assertEqual(self.seen, [])
            fired = a.fire_due_reminders(now=now + 7200)
            self.assertEqual(fired, 1)
            texts = [e["text"] for e in
                     a.transcript()["entries"]]
            self.assertTrue(
                any("remember this" in t for t in texts),
                texts)

    def test_resolved_tombstone_blocks_stale_resend(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._started(tmp)
            now = time.time()
            status, _payload = a.set_undelivered(
                "register", "c-failed1",
                {"client_id": "c-failed1",
                 "text": "dismissed words", "ts": now})
            self.assertEqual(status, 200)
            status, _payload = a.set_undelivered(
                "resolve", "c-failed1")
            self.assertEqual(status, 200)
            status, payload = self._post(
                a, "dismissed words", "c-failed1")
            self.assertEqual(status, 409, payload)
            self.assertEqual(
                payload["code"], "undelivered_resolved")
            self.assertEqual(self.seen, [])
            # A send that really delivered still dedupes as
            # a duplicate, even with a resolved tombstone
            # recorded after its resend succeeded.
            status, payload = self._post(
                a, "real words", "c-real1")
            self.assertEqual(status, 200, payload)
            a.set_undelivered("resolve", "c-real1")
            status, payload = self._post(
                a, "real words", "c-real1")
            self.assertEqual(status, 200, payload)
            self.assertTrue(payload.get("duplicate"), payload)
            self.assertEqual(self.seen, ["real words"])


if __name__ == "__main__":
    unittest.main()
