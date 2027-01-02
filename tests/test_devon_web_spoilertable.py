"""Devon web spoiler inside a table cell.

Before: a ||spoiler|| in a table cell split on its own
pipes, so the row truncated to empty cells -- the hidden
words and every following cell were lost in both UIs,
and a spoiler in the header row killed the whole table
(it fell back to a literal paragraph).

After: splitTableRow treats a valid spoiler (the same
shape the inline token accepts) as one atomic unit, like
a code span, so the cell survives whole and renders as
the usual tap-to-reveal spoiler. Spaced logical-or,
empty and unclosed forms still split as plain pipes,
the links panel lists nothing from inside a spoiler,
read-aloud still hides it, and raw text is unmutated.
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
class SpoilerTableTests(unittest.TestCase):
    def test_spoiler_cell_survives_both_uis(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join([
                _grab(source, "/* rich-render:start",
                      "/* rich-render:end */"),
                _grab(source, "/* links-panel:start",
                      "/* links-panel:end */"),
                _grab(source, "function readAloudSpeechText",
                      "\n}\n"),
            ]))
        self.assertEqual(
            _grab(JS, "/* rich-render:start",
                  "/* rich-render:end */"),
            _grab(CONSOLE, "/* rich-render:start",
                  "/* rich-render:end */"),
            "rich-render block must be identical")
        script = r"""
const blocks = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    ";return {parseRichInline, parseRichBlocks," +
    " extractEntryLinks, readAloudSpeechText};")();
  const head = "| A | B |\n|---|---|\n";
  const linked = head +
    "| ||[docs](https://example.com)|| | x |";
  return {
    cell: f.parseRichBlocks(head +
      "| ||secret|| | x |"),
    mid: f.parseRichBlocks(head +
      "| pre ||secret|| post | x |"),
    header: f.parseRichBlocks(
      "| ||secret|| | B |\n|---|---|\n| 1 | 2 |"),
    two: f.parseRichBlocks(head +
      "| ||one|| and ||two|| | x |"),
    pipeInside: f.parseRichBlocks(head +
      "| ||a | b|| | x |"),
    inline: f.parseRichInline("||secret||"),
    logicalOr: f.parseRichBlocks(head +
      "| a || b | x |"),
    unclosed: f.parseRichBlocks(head +
      "| ||secret | x |"),
    empty: f.parseRichBlocks(head +
      "| |||| | x |"),
    codePipe: f.parseRichBlocks(head +
      "| `a|b` | x |"),
    panel: f.extractEntryLinks(linked),
    speech: f.readAloudSpeechText(head +
      "| ||secret|| | x |"),
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        speech = [r.pop("speech") for r in results]
        self.assertEqual(results[0], results[1],
                         "both UIs must agree")
        r = results[0]
        # The spoiler cell and the cell after it survive.
        self.assertEqual(r["cell"], [{
            "type": "table", "header": ["A", "B"],
            "align": [None, None],
            "rows": [["||secret||", "x"]]}])
        self.assertEqual(r["mid"][0]["rows"],
                         [["pre ||secret|| post", "x"]])
        self.assertEqual(r["header"], [{
            "type": "table",
            "header": ["||secret||", "B"],
            "align": [None, None],
            "rows": [["1", "2"]]}])
        self.assertEqual(r["two"][0]["rows"],
                         [["||one|| and ||two||", "x"]])
        self.assertEqual(r["pipeInside"][0]["rows"],
                         [["||a | b||", "x"]])
        # The surviving cell renders as a spoiler token.
        self.assertEqual(r["inline"], [{
            "type": "spoiler",
            "children": [{"type": "text",
                          "text": "secret"}]}])
        # Non-spoiler pipes keep splitting exactly as
        # before (ragged rows truncate to header width).
        self.assertEqual(r["logicalOr"][0]["rows"],
                         [["a", ""]])
        self.assertEqual(r["unclosed"][0]["rows"],
                         [["", ""]])
        self.assertEqual(r["empty"][0]["rows"],
                         [["", ""]])
        self.assertEqual(r["codePipe"][0]["rows"],
                         [["`a|b`", "x"]])
        # Nothing inside a spoiler lists or is spoken.
        self.assertEqual(r["panel"], [])
        for spoken in speech:
            self.assertNotIn("secret", spoken)
            self.assertIn("Spoiler hidden", spoken)
            self.assertIn("x", spoken)
