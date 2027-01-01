"""Devon web record-truncation honesty (audit4).

Before: send-now over 20000 chars reached Devon whole, but
the synced transcript record silently kept only the first
20000 with no entry flag - every other device, export and
reload presented the cut text as the whole message.
After: record carries text_truncated, stamp + export name
it, edit/delete clear it, forged flags strip.
"""
import json
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import (
    WebAdapter, _clean_transcript_entry)

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE
CAP = 20000


class RecordTruncServerTests(unittest.TestCase):
    def _adapter(self, tmp):
        return WebAdapter(
            host="127.0.0.1", port=0, token="t",
            transcript_dir=tmp, media_dir=tmp)

    def test_record_over_cap_flagged_exact_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            over = a.record_transcript(
                "you", "x" * (CAP + 5))
            self.assertEqual(len(over["text"]), CAP)
            self.assertIs(
                over.get("text_truncated"), True)
            exact = a.record_transcript(
                "devon", "y" * CAP)
            self.assertNotIn("text_truncated", exact)
            snap = a.transcript()["entries"]
            self.assertIs(
                snap[0].get("text_truncated"), True)
            # Persisted reload keeps the flag.
            b = self._adapter(tmp)
            kept = b.transcript()["entries"]
            self.assertIs(
                kept[0].get("text_truncated"), True)
            # Edit to whole text clears it; delete too.
            status, payload = a.edit_transcript_entry(
                over["id"], "short now")
            self.assertEqual(status, 200, payload)
            self.assertNotIn(
                "text_truncated", payload["entry"])
            over2 = a.record_transcript(
                "you", "z" * (CAP + 1))
            status, payload = a.delete_transcript_entry(
                over2["id"])
            self.assertEqual(status, 200, payload)
            self.assertNotIn(
                "text_truncated", payload["entry"])

    def test_clean_entry_forged_flag_strips(self):
        forged = _clean_transcript_entry({
            "role": "you", "text": "hi",
            "text_truncated": True})
        self.assertNotIn("text_truncated", forged)
        # Import text over cap truncates: derived honestly.
        imported = _clean_transcript_entry({
            "role": "you", "text": "x" * (CAP + 1)})
        self.assertEqual(len(imported["text"]), CAP)
        self.assertIs(
            imported.get("text_truncated"), True)
        # Own persisted store keeps it at exactly cap.
        own = _clean_transcript_entry({
            "role": "you", "text": "x" * CAP,
            "text_truncated": True}, allow_deleted=True)
        self.assertIs(own.get("text_truncated"), True)


@unittest.skipUnless(shutil.which("node"), "node required")
class RecordTruncUiTests(unittest.TestCase):
    def _block(self, source, name):
        m = re.search(
            r"/\* " + name + r":start.*?/\* " +
            name + r":end \*/", source, re.S)
        self.assertIsNotNone(m, name)
        return m.group(0)

    def test_stamp_and_export_both_uis(self):
        for name in ("timestamps", "transcript-export"):
            self.assertEqual(
                self._block(JS, name),
                self._block(CONSOLE, name), name)
        blocks = [self._block(JS, "timestamps"),
                  self._block(CONSOLE, "timestamps")]
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {entryStamp};")();
  const ts = 1700000000;
  return {
    trunc: f.entryStamp(
      {ts: ts, text_truncated: true}, "UTC", ""),
    plain: f.entryStamp({ts: ts}, "UTC", ""),
    queued: f.entryStamp(
      {ts: ts, queued: true,
       text_truncated: true}, "UTC", ""),
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for r in json.loads(proc.stdout):
            self.assertIn("20000", r["trunc"]["text"])
            self.assertIn(
                "first 20000", r["trunc"]["title"])
            self.assertNotIn("20000", r["plain"]["text"])
            self.assertNotIn("20000", r["queued"]["text"])
        # Cleaners + export carry the flag in both UIs.
        for src in (JS, CONSOLE):
            self.assertIn("text_truncated", src)
            self.assertGreaterEqual(
                src.count("text_truncated"), 5)
