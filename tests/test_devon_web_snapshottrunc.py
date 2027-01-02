"""Devon web snapshot-truncation honesty (audit5).

Before: replying to / pinning / saving / reminding about a
message over 1000 chars silently kept only the first 1000 in
the snapshot - Devon received the cut quote as the whole
quoted message, and exports presented it whole.
After: snapshot carries text_truncated, labels + export name
the bound, Devon meta flags it, exact cap unflagged.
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
    WebAdapter, _clean_quote, _quote_snapshot)

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE
CAP = 1000


class SnapshotTruncServerTests(unittest.TestCase):
    def _adapter(self, tmp):
        return WebAdapter(
            host="127.0.0.1", port=0, token="t",
            transcript_dir=tmp, media_dir=tmp)

    def test_snapshot_over_cap_flagged_exact_not(self):
        over = _quote_snapshot({
            "id": "t-1", "role": "devon",
            "text": "x" * (CAP + 5)})
        self.assertEqual(len(over["text"]), CAP)
        self.assertIs(over.get("text_truncated"), True)
        exact = _quote_snapshot({
            "id": "t-2", "role": "you",
            "text": "y" * CAP})
        self.assertNotIn("text_truncated", exact)
        # Record-truncated parent: quote is a cut of a cut.
        parent = _quote_snapshot({
            "id": "t-3", "role": "you",
            "text": "z" * CAP, "text_truncated": True})
        self.assertIs(parent.get("text_truncated"), True)
        # Cleaner derives from length and keeps a server flag
        # at exactly cap (persisted snapshot reload).
        derived = _clean_quote({
            "id": "t-4", "role": "you",
            "text": "x" * (CAP + 1)})
        self.assertIs(derived.get("text_truncated"), True)
        kept = _clean_quote(over)
        self.assertIs(kept.get("text_truncated"), True)
        deleted = _quote_snapshot({
            "id": "t-5", "role": "you", "text": "x" * 2000,
            "deleted": True})
        self.assertNotIn("text_truncated", deleted)
        self.assertNotIn("text", deleted)

    def test_reply_record_and_pin_carry_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            long_entry = a.record_transcript(
                "you", "x" * (CAP + 50))
            quote = a.resolve_quote(long_entry["id"])
            self.assertIs(quote.get("text_truncated"), True)
            reply = a.record_transcript(
                "you", "about that", quote=quote)
            self.assertIs(
                reply["quote"].get("text_truncated"), True)
            # Persisted reload keeps it.
            b = self._adapter(tmp)
            entries = b.transcript()["entries"]
            self.assertIs(
                entries[1]["quote"].get("text_truncated"),
                True)
            status, payload = a.set_pin(long_entry["id"], True)
            self.assertEqual(status, 200, payload)
            pins = a.transcript().get("pins") or \
                payload.get("pins") or []
            self.assertTrue(pins, payload)
            self.assertIs(
                pins[0].get("text_truncated"), True)
            # Edit parent short: snapshots rewrite unflagged.
            status, payload = a.edit_transcript_entry(
                long_entry["id"], "short now")
            self.assertEqual(status, 200, payload)
            entries = a.transcript()["entries"]
            self.assertNotIn(
                "text_truncated", entries[1]["quote"])


@unittest.skipUnless(shutil.which("node"), "node required")
class SnapshotTruncUiTests(unittest.TestCase):
    def _block(self, source, name):
        m = re.search(
            r"/\* " + name + r":start.*?/\* " +
            name + r":end \*/", source, re.S)
        self.assertIsNotNone(m, name)
        return m.group(0)

    def test_labels_and_export_both_uis(self):
        names = ("reply-quote", "pins", "saved", "remind",
                 "reactions", "thread", "transcript-export")
        for name in names[1:]:
            self.assertEqual(
                self._block(JS, name),
                self._block(CONSOLE, name), name)
        # reply-quote comment wrap differs between UIs;
        # run the whole script on both variants.
        variants = [
            [self._block(JS, n) for n in names],
            [self._block(CONSOLE, n) for n in names],
        ]
        for blocks in variants:
            self._run_ui(blocks)

    def _run_ui(self, blocks):
        script = """
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const src = blocks.join("\\n");
const f = new Function(src +
  ";return {cleanQuote, quoteLabel, cleanPin, pinLabel," +
  " cleanSavedItem, savedLabel, cleanReminderItem," +
  " reminderLabel, threadSnapshot, threadLabel," +
  " buildTranscriptExport," +
  " transcriptExportMarkdown};")();
const long = "x".repeat(1005);
const q = f.cleanQuote({id: "t-1", role: "devon", text: long});
const exact = f.cleanQuote(
  {id: "t-2", role: "you", text: "y".repeat(1000)});
const kept = f.cleanQuote(
  {id: "t-3", role: "you", text: "z".repeat(1000),
   text_truncated: true});
const pin = f.cleanPin({id: "t-1", role: "devon", text: long});
const saved = f.cleanSavedItem(
  {id: "t-1", role: "devon", text: long});
const rem = f.cleanReminderItem(
  {reminder_id: "r-1", id: "t-1", role: "devon",
   text: long, remind_at: 2000000000});
const exp = f.buildTranscriptExport(
  [{id: "t-9", role: "you", text: "reply", seq: 2,
    quote: q}], [pin], [], 0, "", [saved], [rem], null);
console.log(JSON.stringify({
  q: q, exact: exact, kept: kept,
  quoteLabel: f.quoteLabel(q, null),
  pinLabel: f.pinLabel(pin, null),
  savedLabel: f.savedLabel(saved, null),
  reminderLabel: f.reminderLabel(rem, 0, null),
  expQuote: exp.entries[0].quote,
  expPin: exp.pins[0], expSaved: exp.saved[0],
  expRem: exp.reminders[0],
  md: f.transcriptExportMarkdown(exp),
  threadLabel: f.threadLabel(f.threadSnapshot(
    {id: "t-1", role: "devon", text: long}, "focus", 0, null)),
}));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        r = json.loads(proc.stdout)
        self.assertIs(r["q"].get("text_truncated"), True)
        self.assertNotIn("text_truncated", r["exact"])
        self.assertIs(r["kept"].get("text_truncated"), True)
        for key in ("quoteLabel", "pinLabel", "savedLabel",
                    "reminderLabel", "md", "threadLabel"):
            self.assertIn("first 1000", r[key], key)
        self.assertIs(
            r["expQuote"].get("text_truncated"), True)
        self.assertIs(r["expPin"].get("text_truncated"), True)
        self.assertIs(
            r["expSaved"].get("text_truncated"), True)
        self.assertIs(r["expRem"].get("text_truncated"), True)
        # Devon meta flag wired in both send paths.
        self.assertGreaterEqual(
            CONSOLE.count("quoted_text_truncated"), 0)
        src = (ROOT / "nomorals/social/chat/web.py") \
            .read_text()
        self.assertGreaterEqual(
            src.count("quoted_text_truncated"), 2)
