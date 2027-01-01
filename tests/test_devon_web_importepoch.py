"""Devon web legacy-import epoch honesty (audit17).

Before: clear-everywhere bumped the epoch and purged the synced
transcript, but a stale device's pre-sync legacy history still
imported afterwards - syncTranscript runs legacy import BEFORE
the epoch check, the console already sent its epoch and the
server ignored it, and the web UI sent no epoch at all. Cleared
words resurrected server-side for every device.

After: import carries the client's epoch; a mismatch refuses
409 transcript_cleared, nothing imported, and both UIs drop
the refused legacy entries locally (pre-clear history) and
proceed to adopt the new epoch. Matching epoch imports as
before; an absent epoch (old cached client) still imports -
named residual.
"""
import json
import pathlib
import tempfile
import time
import unittest
import urllib.error
import urllib.request

from nomorals.social.chat.web import WebAdapter

SECRET = "audit17-secret"
ROOT = pathlib.Path(__file__).resolve().parent.parent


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


class ImportEpochTests(unittest.TestCase):
    def _started(self, tmp):
        adapter = WebAdapter(host="127.0.0.1", port=0,
                             token=SECRET, media_dir=tmp)
        self.assertTrue(adapter.start(lambda m: None))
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

    def test_stale_epoch_import_refused_after_clear(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(tmp)
            status, _ = self._post(
                adapter, "/console/transcript/import",
                {"entries": [{"id": "c-old1", "role": "you",
                              "text": "before clear"}],
                 "epoch": 0})
            self.assertEqual(status, 200)
            status, cleared = self._post(
                adapter, "/console/transcript/clear", {})
            self.assertEqual((status, cleared["epoch"]), (200, 1))
            # Stale device (epoch 0) imports legacy after clear.
            status, body = self._post(
                adapter, "/console/transcript/import",
                {"entries": [{"id": "c-old2", "role": "you",
                              "text": "cleared words return"}],
                 "epoch": 0})
            self.assertEqual(status, 409)
            self.assertEqual(body["code"], "transcript_cleared")
            self.assertNotIn("cleared words return",
                             self._texts(adapter))

    def test_matching_epoch_imports_and_absent_epoch_legacy(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(tmp)
            self._post(adapter, "/console/transcript/clear", {})
            status, body = self._post(
                adapter, "/console/transcript/import",
                {"entries": [{"id": "c-new1", "role": "you",
                              "text": "post clear legacy"}],
                 "epoch": 1})
            self.assertEqual(status, 200)
            self.assertEqual(body["imported"], 1)
            # Old cached client sends no epoch: still imports.
            status, body = self._post(
                adapter, "/console/transcript/import",
                {"entries": [{"id": "c-new2", "role": "you",
                              "text": "old client legacy"}]})
            self.assertEqual(status, 200)
            self.assertEqual(body["imported"], 1)

    def test_bad_epoch_refused_nothing_imported(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(tmp)
            for bad in ("0", -1, True, 1.5):
                status, body = self._post(
                    adapter, "/console/transcript/import",
                    {"entries": [{"id": "c-bad", "role": "you",
                                  "text": "junk epoch"}],
                     "epoch": bad})
                self.assertEqual(status, 400, bad)
                self.assertEqual(body["code"], "invalid_epoch")
            self.assertEqual(self._texts(adapter), [])

    def test_both_uis_send_epoch_and_drop_refused_legacy(self):
        app = (ROOT / "web/vercel/app.js").read_text()
        self.assertIn("epoch: chatSyncEpoch", app)
        self.assertIn("transcript_cleared", app)
        web = (ROOT / "nomorals/social/chat/web.py").read_text()
        self.assertIn("epoch:syncEpoch", web)
        self.assertIn("transcript_cleared", web)
        # Drop-on-refusal wiring present in both UIs.
        self.assertIn("dropRefusedLegacy", app)
        self.assertIn("dropRefusedLegacy", web)


if __name__ == "__main__":
    unittest.main()
