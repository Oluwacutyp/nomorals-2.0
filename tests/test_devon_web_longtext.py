"""Devon web long-text honesty (audit3).

Before: editing a message or scheduling a send with more
than 20000 characters silently truncated the text at the
transcript bound and reported success - the edited entry
lost its tail on every device, and the scheduled message
fired to Devon with its tail missing, neither named.
After: both refuse in words naming the bound, nothing
changed / nothing scheduled, the words stay in the box;
exactly 20000 still works. Both UIs pre-check so the
refusal is instant, the server is the truth.
"""
import json
import pathlib
import re
import shutil
import subprocess
import tempfile
import time
import unittest

from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import WebAdapter

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE
CAP = 20000


class LongTextServerTests(unittest.TestCase):
    def _adapter(self, tmp):
        return WebAdapter(
            host="127.0.0.1", port=0, token="test-token",
            transcript_dir=tmp, media_dir=tmp)

    def test_edit_over_cap_refuses_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._adapter(tmp)
            entry = adapter.record_transcript(
                "you", "ship it")
            status, payload = \
                adapter.edit_transcript_entry(
                    entry["id"], "x" * (CAP + 1))
            self.assertEqual(status, 400, payload)
            self.assertEqual(
                payload.get("code"), "text_too_long")
            self.assertIn("20000", payload.get("error", ""))
            self.assertIn(
                "nothing was changed",
                payload.get("error", ""))
            snap = adapter.transcript()
            kept = [e for e in snap["entries"]
                    if e["id"] == entry["id"]]
            self.assertEqual(kept[0]["text"], "ship it")
            self.assertNotIn("edited", kept[0])
            # Exactly at the cap still edits.
            status, payload = \
                adapter.edit_transcript_entry(
                    entry["id"], "y" * CAP)
            self.assertEqual(status, 200, payload)
            self.assertEqual(
                len(payload["entry"]["text"]), CAP)

    def test_schedule_over_cap_refuses_unscheduled(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._adapter(tmp)
            now = time.time()
            status, payload = adapter.schedule_message(
                "x" * (CAP + 1), now + 3600, now=now)
            self.assertEqual(status, 400, payload)
            self.assertEqual(
                payload.get("code"), "text_too_long")
            self.assertIn("20000", payload.get("error", ""))
            self.assertIn(
                "nothing was scheduled",
                payload.get("error", ""))
            self.assertEqual(adapter.list_scheduled(), [])
            # Exactly at the cap still schedules whole.
            status, payload = adapter.schedule_message(
                "y" * CAP, now + 3600, now=now)
            self.assertEqual(status, 200, payload)
            self.assertEqual(
                len(payload["scheduled_item"]["text"]), CAP)


@unittest.skipUnless(shutil.which("node"), "node required")
class LongTextUiTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* scheduled:start.*?/\* scheduled:end \*/",
            source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_scheduled_validate_both_uis(self):
        self.assertEqual(self._extract(JS),
                         self._extract(CONSOLE),
                         "pure scheduled block identical")
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {scheduledValidate};")();
  const now = 1700000000000;
  return {
    over: f.scheduledValidate(
      "x".repeat(20001), now + 3600000, now, 0),
    exact: f.scheduledValidate(
      "x".repeat(20000), now + 3600000, now, 0),
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        self.assertFalse(r["over"]["ok"])
        self.assertIn("20000", r["over"]["error"])
        self.assertIn(
            "Nothing was scheduled", r["over"]["error"])
        self.assertTrue(r["exact"]["ok"])

    def test_edit_precheck_wired_both_uis(self):
        phrase = "Edited text is over 20000 characters"
        self.assertTrue(phrase in JS, "web edit pre-check")
        self.assertTrue(
            phrase in CONSOLE, "console edit pre-check")


if __name__ == "__main__":
    unittest.main()
