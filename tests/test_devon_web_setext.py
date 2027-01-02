"""Devon web setext headings: Title / ===== and Sub / -----.

Before: the underline form a model emits copying markdown
from docs rendered as a plain paragraph with a literal
"=====" line, and "Subtitle\\n-----" became a paragraph
plus a horizontal rule -- the heading was lost either way.

After: a paragraph followed by an = or - underline is a
level-1 / level-2 heading (multi-line titles included,
inline markup inside resolves). A rule after a blank line,
a standalone underline, list/table/quote forms and code
spans stay exactly as before. Read-aloud drops the
underline instead of speaking it. Raw text is unmutated,
so search, export and copy see exactly what Devon sent.
"""
import json
import pathlib
import re
import shutil
import subprocess
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


def _grab(source, start, end):
    match = re.search(re.escape(start) + r".*?" +
                      re.escape(end), source, re.S)
    assert match, start
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class SetextTests(unittest.TestCase):
    def test_setext_headings_both_uis(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join([
                _grab(source, "/* rich-render:start",
                      "/* rich-render:end */"),
                _grab(source, "function readAloudSpeechText",
                      "\n}\n"),
            ]))
        self.assertEqual(blocks[0], blocks[1],
                         "rich-render must be identical")
        script = r"""
const blocks = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    ";return {parseRichBlocks, parseRichInline," +
    " readAloudSpeechText};")();
  const shape = function (bs) {
    return bs.map(function (b) {
      return {type: b.type, level: b.level || 0,
        text: b.text || ""}; }); };
  return {
    h1: shape(f.parseRichBlocks("Title\n=====\n\nBody")),
    h2: shape(f.parseRichBlocks("Subtitle\n-----\n\nBody")),
    multi: shape(f.parseRichBlocks(
      "Multi\nline title\n===")),
    inline: f.parseRichInline("A **bold** title"),
    rule: shape(f.parseRichBlocks("Para\n\n---\n\nNext")),
    lone: shape(f.parseRichBlocks("=====")),
    list: shape(f.parseRichBlocks("- item\n---")),
    quote: shape(f.parseRichBlocks("> quote\n===")),
    table: shape(f.parseRichBlocks(
      "a | b\n--- | ---\n1 | 2")),
    spaced: shape(f.parseRichBlocks("Head\n  ==  \n\nx")),
    speech: f.readAloudSpeechText(
      "Title\n=====\n\nSub\n-----\n\nBody text."),
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for got in json.loads(proc.stdout):
            self.assertEqual(got["h1"], [
                {"type": "heading", "level": 1,
                 "text": "Title"},
                {"type": "paragraph", "level": 0,
                 "text": "Body"}])
            self.assertEqual(got["h2"], [
                {"type": "heading", "level": 2,
                 "text": "Subtitle"},
                {"type": "paragraph", "level": 0,
                 "text": "Body"}])
            self.assertEqual(got["multi"], [
                {"type": "heading", "level": 1,
                 "text": "Multi\nline title"}])
            self.assertEqual(got["rule"][1]["type"], "rule")
            self.assertEqual(got["lone"], [
                {"type": "paragraph", "level": 0,
                 "text": "====="}])
            self.assertEqual(got["list"][0]["type"], "list")
            self.assertEqual(got["list"][1]["type"], "rule")
            self.assertEqual(got["quote"][0]["type"], "quote")
            self.assertEqual(got["table"][0]["type"], "table")
            self.assertEqual(got["spaced"][0], {
                "type": "heading", "level": 1, "text": "Head"})
            self.assertNotIn("=", got["speech"])
            self.assertIn("Title", got["speech"])
            self.assertIn("Body text", got["speech"])


if __name__ == "__main__":
    unittest.main()
