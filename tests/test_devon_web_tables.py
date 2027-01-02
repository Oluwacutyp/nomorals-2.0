"""Devon web tables: markdown tables render as real tables.

Before: rich text rendered links/emphasis/lists/headings/quotes
in both web UIs, but a markdown table in a Devon reply showed
as raw pipe punctuation in a plain paragraph.

After: both UIs parse tables with the identical pure rich-render
parser (header, delimiter alignment, body rows) and build a
horizontally scrollable <table> from textContent/text nodes
only, so markup in a cell stays inert words and cell rich text
(bold, links, inline code) still renders. Malformed tables —
bad delimiter row, header/delimiter count mismatch — stay
literal words. Code segments are split out first and render
untouched, and the raw text is never mutated, so transcript
search, export and reply quotes still see exactly what Devon
sent.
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
CSS = (ROOT / "web/vercel/styles.css").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


@unittest.skipUnless(shutil.which("node"), "node required")
class TableLogicTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* rich-render:start.*?"
            r"/\* rich-render:end \*/", source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure rich-render block must be identical")
        script = """
const blocks = JSON.parse(require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {parseRichInline, parseRichBlocks};")();
  return {
    basic: f.parseRichBlocks(
      "| Name | Score | Note |\\n" +
      "| :--- | ---: | :---: |\\n" +
      "| **Ada** | 9 | [docs](https://example.com) |\\n" +
      "| Bo | 7 | `x|y` |"),
    noOuter: f.parseRichBlocks(
      "a | b\\n--- | ---\\n1 | 2"),
    single: f.parseRichBlocks("| only |\\n| --- |\\n| cell |"),
    escapedPipe: f.parseRichBlocks(
      "| a | b |\\n| --- | --- |\\n| x \\\\| y | z |"),
    ragged: f.parseRichBlocks(
      "| a | b |\\n| --- | --- |\\n| 1 |\\n| 1 | 2 | 3 |"),
    headerOnly: f.parseRichBlocks("| a | b |\\n| --- | --- |"),
    surrounded: f.parseRichBlocks(
      "intro words\\n\\n| a |\\n| --- |\\n| 1 |\\n\\nafter"),
    afterPara: f.parseRichBlocks(
      "intro\\n| a | b |\\n| --- | --- |\\n| 1 | 2 |"),
    inQuote: f.parseRichBlocks(
      "> | a | b |\\n> | --- | --- |\\n> | 1 | 2 |"),
    badDelim: f.parseRichBlocks(
      "| a | b |\\n| --- | nope |\\n| 1 | 2 |"),
    countMismatch: f.parseRichBlocks(
      "| a | b | c |\\n| --- | --- |\\n| 1 | 2 | 3 |"),
    noDelim: f.parseRichBlocks("| a | b |\\n| 1 | 2 |"),
    setextNotTable: f.parseRichBlocks("title\\n---"),
    markupCell: f.parseRichBlocks(
      "| a |\\n| --- |\\n| <img src=x onerror=alert(1)> |"),
    cellInline: f.parseRichInline("**bold** [x](javascript:alert)"),
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script], input=json.dumps(blocks),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        self.assertEqual(r["basic"], [{
            "type": "table",
            "header": ["Name", "Score", "Note"],
            "align": ["left", "right", "center"],
            "rows": [["**Ada**", "9",
                      "[docs](https://example.com)"],
                     ["Bo", "7", "`x|y`"]],
        }])
        self.assertEqual(r["noOuter"], [{
            "type": "table", "header": ["a", "b"],
            "align": [None, None], "rows": [["1", "2"]]}])
        self.assertEqual(r["single"], [{
            "type": "table", "header": ["only"],
            "align": [None], "rows": [["cell"]]}])
        self.assertEqual(r["escapedPipe"][0]["rows"],
                         [["x | y", "z"]])
        # Ragged body rows pad/truncate to the header width.
        self.assertEqual(r["ragged"][0]["rows"],
                         [["1", ""], ["1", "2"]])
        self.assertEqual(r["headerOnly"][0]["rows"], [])
        self.assertEqual(
            [b["type"] for b in r["surrounded"]],
            ["paragraph", "table", "paragraph"])
        self.assertEqual(
            [b["type"] for b in r["afterPara"]],
            ["paragraph", "table"])
        self.assertEqual(r["inQuote"][0]["type"], "quote")
        # Malformed tables stay literal words, never a table.
        for key in ("badDelim", "countMismatch", "noDelim"):
            self.assertTrue(all(
                b["type"] == "paragraph" for b in r[key]), key)
        self.assertIn("nope", r["badDelim"][0]["text"])
        # "title\n---" is a setext heading, never a table
        # (audit141); it was paragraph+rule before setext.
        self.assertEqual(
            [b["type"] for b in r["setextNotTable"]],
            ["heading"])
        # Markup in a cell is carried as raw cell text; the DOM
        # builder renders it via textContent/inline tokens only.
        self.assertEqual(r["markupCell"][0]["rows"],
                         [["<img src=x onerror=alert(1)>"]])
        self.assertEqual(r["cellInline"][0]["type"], "strong")
        self.assertTrue(all(
            t["type"] != "link" for t in r["cellInline"]))

    def test_wiring_both_uis(self):
        # Vercel UI: scrollable table DOM, alignment, cell rich
        # text, no innerHTML of reply words.
        for needle in ('b.type === "table"',
                       'prefix + "table-wrap"',
                       'document.createElement("table")',
                       'document.createElement("thead")',
                       'document.createElement("tbody")',
                       "td.style.textAlign = b.align[idx]",
                       "parseRichInline(cell)"):
            self.assertIn(needle, JS)
            self.assertIn(needle, CONSOLE)
        self.assertIn("parseCodeSegments(text)", JS)
        self.assertNotIn("body.innerHTML", JS)
        self.assertNotIn("body.innerHTML", CONSOLE)
        for cls in (".chat-rich-table-wrap", ".chat-rich-table",
                    ".chat-rich-th", ".chat-rich-td"):
            self.assertIn(cls, CSS)
        self.assertIn("overflow-x: auto", CSS)
        for cls in (".richtable-wrap{", ".richtable{",
                    ".richth", ".richtd"):
            self.assertIn(cls, CONSOLE)
        self.assertIn("overflow-x:auto", CONSOLE)
        # Raw-text consumers untouched.
        self.assertIn("entrySearchFields", JS)
        self.assertIn("entrySearchFields", CONSOLE)

    def test_console_script_parses(self):
        match = re.search(r"<script>(.*)</script>", CONSOLE, re.S)
        self.assertIsNotNone(match)
        proc = subprocess.run(
            ["node", "-e",
             "new Function(require('fs').readFileSync(0, 'utf8'))"],
            input=match.group(1), capture_output=True, text=True,
            timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
