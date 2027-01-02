"""Devon web route-bounds coherence (consol25).

Before: a 4000-digit remind_at/send_at crashed
the handler (float OverflowError, connection
dropped, no JSON) on reminders/snooze/
scheduled/reschedule; non-string message text
was str()-coerced and delivered ("['a', 'b']",
"True", 4000 digits) and a numeric session_id
coerced through, unlike edit/scheduled; an
attachment name/mime list coerced to "['y']";
a 5000-digit Range bound crashed media serve
(int digit limit); persisted scheduled bool
send_at read as 1.0 (overdue, fired at once)
and a numeric-string send_at was held; a
4000-digit import epoch was accepted.
After: route ts converts or refuses by name,
words/session/attachment fields are strings or
refuse/strip, range bounds clamp, persisted
scheduled times are real numbers only, epoch
is safe-int. Valid traffic unchanged.
Landed != live.
"""
import json
import pathlib
import tempfile
import time
import unittest
import urllib.error
import urllib.request

from nomorals.social.chat.web import (
    WebAdapter, _decode_attachment)

BIG = "9" * 4000


class RouteBoundsTests(unittest.TestCase):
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
        return adapter, seen, tmp

    def _post(self, adapter, path, raw):
        req = urllib.request.Request(
            f"http://127.0.0.1:{adapter.port}{path}",
            data=raw.encode(), method="POST",
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(
                    req, timeout=5) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def test_huge_int_ts_refuses_by_name(self):
        adapter, _seen, _tmp = self._started()
        for path, body, code in (
                ("/console/reminders",
                 '{"id":"e1","remind_at":%s}' % BIG,
                 "invalid_remind_at"),
                ("/console/reminders/snooze",
                 '{"id":"remind-abc","remind_at":%s}'
                 % BIG, "invalid_remind_at"),
                ("/console/scheduled",
                 '{"text":"hi","send_at":%s}' % BIG,
                 "invalid_send_at"),
                ("/console/scheduled/reschedule",
                 '{"id":"sched-abc","send_at":%s}'
                 % BIG, "invalid_send_at")):
            status, payload = self._post(
                adapter, path, body)
            self.assertEqual(status, 400, path)
            self.assertEqual(payload["code"], code, path)
        # A real future time still schedules.
        status, payload = self._post(
            adapter, "/console/scheduled",
            json.dumps({"text": "hi",
                        "send_at": time.time() + 3600}))
        self.assertEqual(status, 200, payload)

    def test_non_string_text_and_session_refuse(self):
        adapter, seen, _tmp = self._started()
        for raw in ('{"text":12345}',
                    '{"text":["a","b"]}',
                    '{"text":true}',
                    '{"text":%s}' % BIG,
                    '{"text":"hi","session_id":12345}'):
            status, _payload = self._post(
                adapter, "/console/message", raw)
            self.assertEqual(status, 400, raw[:40])
        self.assertEqual(seen, [])
        status, _payload = self._post(
            adapter, "/console/message",
            '{"text":"hi","session_id":"web-abc123"}')
        self.assertEqual(status, 200)
        self.assertEqual([m.text for m in seen], ["hi"])
        # Attachment-only (null text) still sends.
        status, _payload = self._post(
            adapter, "/console/message",
            json.dumps({"text": None, "attachment": {
                "name": "a.txt", "mime": "text/plain",
                "data_b64": "aGk="}}))
        self.assertEqual(status, 200)

    def test_attachment_fields_never_coerce(self):
        body, name, mime, _kind, _voice = \
            _decode_attachment({
                "mime": ["text/plain"],
                "name": ["y.txt"],
                "data_b64": "aGk="})
        self.assertEqual(body, b"hi")
        self.assertEqual(name, "file")
        self.assertEqual(mime, "application/octet-stream")
        _b, name, mime, _k, _v = _decode_attachment({
            "mime": "text/plain", "name": "a.txt",
            "data_b64": "aGk="})
        self.assertEqual((name, mime),
                         ("a.txt", "text/plain"))

    def test_range_bound_and_scheduled_loader(self):
        adapter, _seen, tmp = self._started()
        desc, _path = adapter.register_upload(
            b"hello world", name="a.txt",
            mime="text/plain", kind="document",
            caption="")
        for rng, want in (
                ("bytes=0-4", (206, b"hello")),
                ("bytes=" + "9" * 5000 + "-",
                 (416, None)),
                ("bytes=-" + "9" * 5000,
                 (206, b"hello world")),
                ("bytes=0-" + "9" * 5000,
                 (206, b"hello world"))):
            req = urllib.request.Request(
                f"http://127.0.0.1:{adapter.port}"
                f"/console/media?id={desc['id']}",
                headers={"Range": rng})
            try:
                with urllib.request.urlopen(
                        req, timeout=5) as resp:
                    got = (resp.status, resp.read())
            except urllib.error.HTTPError as exc:
                got = (exc.code, None)
            self.assertEqual(got[0], want[0], rng[:16])
            if want[1] is not None:
                self.assertEqual(got[1], want[1])
        pathlib.Path(tmp, "scheduled.json").write_text(
            json.dumps({"version": 1, "scheduled": [
                {"id": "s1", "text": "booltime",
                 "send_at": True, "created_ts": True},
                {"id": "s2", "text": "strtime",
                 "send_at": "4102444700",
                 "created_ts": "123"},
                {"id": "s3", "text": "ok",
                 # In-window (consol44 pending-tail
                 # law drops beyond max-ahead).
                 "send_at": int(time.time()) + 3600,
                 "created_ts": 123}]}))
        loaded = WebAdapter(
            host="127.0.0.1", port=0, token="",
            transcript_dir=tmp)
        self.assertEqual(
            [i["id"] for i in loaded._scheduled],
            ["s3"])
        status, payload = self._post(
            adapter, "/console/transcript/import",
            '{"entries":[],"epoch":%s}' % BIG)
        self.assertEqual(status, 400)
        self.assertEqual(payload["code"], "invalid_epoch")


if __name__ == "__main__":
    unittest.main()
