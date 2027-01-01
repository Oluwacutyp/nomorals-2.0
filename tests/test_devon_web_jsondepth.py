"""Devon web hostile-JSON coherence (consol26).

Before: a 10000-deep nested JSON body (well
under the 1 MiB bound) raised RecursionError
in json.loads, killing the handler thread and
dropping the connection with no JSON answer on
every POST route; the same depth in a persisted
transcript/scheduled/reminders/media-index file
crashed adapter construction instead of the
corrupt-quarantine every other bad shape gets.
A lone-surrogate string ("\\ud800") was
delivered, stored and re-emitted verbatim --
text no UTF-8 encoder downstream can carry.
After: deep nesting refuses/quarantines by the
existing invalid-JSON/corrupt paths, lone
surrogates scrub to U+FFFD at the JSON
boundary (valid surrogate-pair emoji decode
unchanged), valid traffic unchanged.
Landed != live.
"""
import json
import pathlib
import tempfile
import time
import unittest
import urllib.error
import urllib.request

from nomorals.social.chat.web import WebAdapter

DEEP = "[" * 20000 + "]" * 20000


class JsonDepthTests(unittest.TestCase):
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

    def test_deep_nested_body_refuses_by_name(self):
        adapter, seen, _tmp = self._started()
        for path, body in (
                ("/console/preferences",
                 '{"theme":"dark","x":%s}' % DEEP),
                ("/console/message",
                 '{"text":"hi","x":%s}' % DEEP),
                ("/console/transcript/import",
                 '{"entries":[{"id":"e1","x":%s}]}'
                 % DEEP)):
            status, payload = self._post(
                adapter, path, body)
            self.assertEqual(status, 400, path)
            self.assertEqual(
                payload["error"], "invalid JSON", path)
        self.assertEqual(seen, [])
        # Valid traffic still works afterwards.
        status, _payload = self._post(
            adapter, "/console/message",
            '{"text":"hi"}')
        self.assertEqual(status, 200)
        self.assertEqual([m.text for m in seen], ["hi"])

    def test_deep_nested_persisted_quarantines(self):
        for name, shape, attr, code in (
                ("transcript.json",
                 '{"version":1,"entries":[],"x":%s}',
                 "_transcript_error",
                 "corrupt_transcript"),
                ("scheduled.json",
                 '{"version":1,"scheduled":[],"x":%s}',
                 "_scheduled_error", "corrupt_scheduled"),
                ("reminders.json",
                 '{"version":1,"reminders":[],"x":%s}',
                 "_reminders_error", "corrupt_reminders")):
            tmp = tempfile.mkdtemp()
            pathlib.Path(tmp, name).write_text(
                shape % DEEP)
            adapter = WebAdapter(
                host="127.0.0.1", port=0, token="",
                transcript_dir=tmp)
            self.assertEqual(
                getattr(adapter, attr), code, name)
            self.assertTrue(
                list(pathlib.Path(tmp).glob(
                    name + ".corrupt-*")), name)
        tmp = tempfile.mkdtemp()
        pathlib.Path(tmp, "index.json").write_text(
            '{"version":1,"items":{},"x":%s}' % DEEP)
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token="",
            media_dir=tmp)
        self.assertEqual(
            adapter._media_store_error, "corrupt_index")
        self.assertTrue(
            list(pathlib.Path(tmp).glob(
                "index.json.corrupt-*")))

    def test_lone_surrogates_scrub_at_boundary(self):
        adapter, seen, _tmp = self._started()
        status, _payload = self._post(
            adapter, "/console/message",
            r'{"text":"bad \ud800 end \ud83d\ude00"}')
        self.assertEqual(status, 200)
        self.assertEqual(
            [m.text for m in seen],
            ["bad \ufffd end \U0001f600"])
        # Every delivered/stored word is UTF-8
        # encodable -- no lone surrogate rides.
        seen[0].text.encode("utf-8")
        status, payload = self._post(
            adapter, "/console/draft",
            r'{"draft":{"text":"x \udc00 y"},'
            r'"base_rev":0}')
        self.assertEqual(status, 200, payload)
        self.assertEqual(
            payload["composer_draft"]["draft"]["text"],
            "x \ufffd y")
        status, payload = self._post(
            adapter, "/console/presence",
            r'{"device":"dev-abc123","ui":"web",'
            r'"label":"Me \ud800"}')
        self.assertEqual(status, 200, payload)
        self.assertEqual(
            payload["presence"][0]["label"],
            "Me \ufffd")


if __name__ == "__main__":
    unittest.main()
