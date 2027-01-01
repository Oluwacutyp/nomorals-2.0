"""Devon web copy-message-text.

Before: only fenced code blocks had a Copy button; copying a
whole message meant selecting rendered rich text by hand
(quote block, stamp and labels included).

After: every entry in both UIs carries a Copy button that
copies the entry's raw words only — never the quote, stamp,
edited/queued/undelivered labels, attachment descriptors or
any credential. Deleted and attachment-only entries say so
in words instead of copying a tombstone or a synthetic
"[image: name]" label; captions are real words and copy.
Clipboard failure says so honestly, with a textarea fallback.
"""
import json
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CSS = (ROOT / "web/vercel/styles.css").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


@unittest.skipUnless(shutil.which("node"), "node required")
class CopyLogicTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* message-copy:start.*?/\* message-copy:end \*/",
            source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        self.assertEqual(self._extract(JS), self._extract(CONSOLE),
                         "pure copy block must be identical")
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {copyEntryText, copySyntheticOnly," +
    " messageCopyFeedbackText};")();
  const img = { id: "abc123", kind: "image", name: "cat.png",
    caption: "", mime: "image/png",
    path: "/srv/secret/cat.png", token: "tok-secret" };
  return {
    plain: f.copyEntryText({ role: "devon",
      text: "**bold** and `code`\\nsecond line" }),
    quoted: f.copyEntryText({ role: "you", text: "my words",
      quote: { id: "q1", role: "devon", text: "quoted words" },
      edited: true, queued: true }),
    deleted: f.copyEntryText({ role: "you", text: "gone",
      deleted: true }),
    attachOnly: f.copyEntryText({ role: "devon", text: "",
      attachments: [img] }),
    synthetic: f.copyEntryText({ role: "you",
      text: "[image: cat.png]", attachments: [img] }),
    syntheticNoAtts: f.copyEntryText({ role: "you",
      text: "[image: cat.png] [document: a.pdf]" }),
    captionLabel: f.copyEntryText({ role: "you",
      text: "look at this [image: cat.png]",
      attachments: [Object.assign({}, img,
        { caption: "look at this" })] }),
    captionOnly: f.copyEntryText({ role: "devon", text: "",
      attachments: [Object.assign({}, img,
        { caption: "a cat" }),
        { id: "d1", kind: "document", name: "a.pdf",
          caption: "the doc", mime: "application/pdf" }] }),
    textWithAtts: f.copyEntryText({ role: "you",
      text: "see attached", attachments: [img] }),
    empty: f.copyEntryText({ role: "devon", text: "   " }),
    bad: [f.copyEntryText(null), f.copyEntryText("hi"),
      f.copyEntryText({ text: 42 })],
    syntheticOnly: [f.copySyntheticOnly("[image: cat.png]"),
      f.copySyntheticOnly("look [image: cat.png]"),
      f.copySyntheticOnly("[note: hi]"),
      f.copySyntheticOnly(""), f.copySyntheticOnly(null)],
    feedback: [f.messageCopyFeedbackText(true),
      f.messageCopyFeedbackText(false)],
    long: f.copyEntryText(
      { text: "x".repeat(25000) }).text.length
  };
});
console.log(JSON.stringify(out));
"""
        raw = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(raw.returncode, 0, raw.stderr)
        first, second = json.loads(raw.stdout)
        self.assertEqual(first, second)
        self.assertEqual(first["plain"], {
            "ok": True,
            "text": "**bold** and `code`\nsecond line",
            "note": ""})
        # Raw words only: no quote, no labels.
        self.assertEqual(first["quoted"]["text"], "my words")
        self.assertFalse(first["deleted"]["ok"])
        self.assertIn("deleted", first["deleted"]["note"])
        self.assertEqual(first["deleted"]["text"], "")
        self.assertFalse(first["attachOnly"]["ok"])
        self.assertIn("attachment-only",
                      first["attachOnly"]["note"])
        self.assertFalse(first["synthetic"]["ok"])
        self.assertFalse(first["syntheticNoAtts"]["ok"])
        self.assertEqual(first["captionLabel"]["text"],
                         "look at this")
        self.assertEqual(first["captionOnly"]["text"],
                         "a cat\nthe doc")
        self.assertEqual(first["textWithAtts"]["text"],
                         "see attached")
        self.assertFalse(first["empty"]["ok"])
        self.assertTrue(all(not b["ok"] for b in first["bad"]))
        self.assertEqual(first["syntheticOnly"],
                         [True, False, False, False, False])
        self.assertEqual(first["feedback"][0], "Copied")
        self.assertIn("Copy failed", first["feedback"][1])
        self.assertEqual(first["long"], 20000)
        # No descriptor or credential ever rides along.
        blob = json.dumps(first)
        for secret in ("abc123", "image/png", "/srv/secret",
                       "tok-secret"):
            self.assertNotIn(secret, blob)

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            for needle in ("copyButton(", "copyEntryText(",
                           "copyTextToClipboard(",
                           "messageCopyFeedbackText",
                           "Nothing to copy",
                           "Copy message text",
                           "navigator.clipboard.writeText",
                           'execCommand("copy")'):
                self.assertIn(needle, source)
        self.assertIn(".chat-copy-btn", CSS)
        self.assertIn("button.copybtn", CONSOLE)
        # Every entry path appends the button: text + media in
        # both UIs (definition + call sites).
        self.assertGreaterEqual(JS.count("copyButton("), 3)
        self.assertGreaterEqual(CONSOLE.count("copyButton("), 3)
        # Code-block copy still routes through the shared helper.
        self.assertIn("copyFeedbackText", JS)
        self.assertIn("copyFeedbackText", CONSOLE)
        script = re.search(r"<script>(.*)</script>", CONSOLE, re.S)
        self.assertIsNotNone(script)
        with tempfile.NamedTemporaryFile(
                "w", suffix=".js", delete=False) as fh:
            fh.write(script.group(1))
            tmp = fh.name
        raw = subprocess.run(["node", "--check", tmp],
                             capture_output=True, text=True,
                             timeout=30)
        self.assertEqual(raw.returncode, 0, raw.stderr)


if __name__ == "__main__":
    unittest.main()
