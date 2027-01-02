"""Devon web multi-backtick code spans.

Before: a reply showing code that itself contains a
backtick -- the standard double-backtick form
``a `b` c`` -- rendered garbled in both UIs: a stray
tick, a code span holding only "a ", then loose words
and trailing ticks. The same single-tick assumption
split a table cell holding ``a|b`` at the pipe, let a
reference link or footnote marker inside a double-tick
span resolve as if it were live, and listed a link
inside such a span in the links panel.

After: a code span opens with a run of backticks and
closes only on a run of the same length (one padding
space stripped each side, as CommonMark), everywhere
the single-tick form already worked: inline rendering,
table cells, reference/footnote masking, the links
panel, parseInlineCode and read-aloud. An unclosed run
stays literal words and a longer run does not close a
shorter span.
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
class CodeSpanTests(unittest.TestCase):
    def _run(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join([
                _grab(source, "/* code-render:start",
                      "/* code-render:end */"),
                _grab(source, "/* rich-render:start",
                      "/* rich-render:end */"),
                _grab(source, "/* links-panel:start",
                      "/* links-panel:end */"),
                _grab(source, "function readAloudSpeechText",
                      "\n}\n"),
            ]))
        for name in ("code-render", "rich-render",
                     "links-panel"):
            self.assertEqual(
                _grab(JS, "/* " + name + ":start",
                      "/* " + name + ":end */"),
                _grab(CONSOLE, "/* " + name + ":start",
                      "/* " + name + ":end */"),
                name + " block must be identical")
        script = r"""
const blocks = JSON.parse(require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    ";return {parseRichInline, parseRichBlocks," +
    " parseInlineCode, extractEntryLinks," +
    " readAloudSpeechText};")();
  const table = f.parseRichBlocks(
    "| Expr | Meaning |\n|---|---|\n" +
    "| ``a|b`` | or |");
  return {
    double: f.parseRichInline("Use ``a `b` c`` now"),
    tickAlone: f.parseRichInline("`` ` ``"),
    triple: f.parseRichInline("x ```a `` b``` y"),
    single: f.parseRichInline("run `make test` ok"),
    unclosed: f.parseRichInline("``lonely and `x`"),
    longerNoClose: f.parseRichInline("``a``` b"),
    inBold: f.parseRichInline("**run ``a `b` c``**"),
    tableRows: table[0].rows,
    tableCell: f.parseRichInline(table[0].rows[0][0]),
    refInCode: f.parseRichBlocks(
      "``[docs][d]``\n\n[d]: https://example.com"),
    footInCode: f.parseRichBlocks(
      "``claim[^1]``\n\n[^1]: the note"),
    panel: f.extractEntryLinks(
      "see ``[docs](https://hidden.example)`` and " +
      "https://shown.example/x"),
    inlineParts: f.parseInlineCode(
      "use ``a `b` c`` then `go`"),
    speech: f.readAloudSpeechText(
      "Use ``a `b` c`` now")
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script], input=json.dumps(blocks),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1],
                         "both UIs must agree")
        return results[0]

    def test_multi_backtick_spans_both_uis(self):
        r = self._run()
        self.assertEqual(r["double"], [
            {"type": "text", "text": "Use "},
            {"type": "code", "text": "a `b` c"},
            {"type": "text", "text": " now"}])
        self.assertEqual(r["tickAlone"],
                         [{"type": "code", "text": "`"}])
        self.assertEqual(r["triple"], [
            {"type": "text", "text": "x "},
            {"type": "code", "text": "a `` b"},
            {"type": "text", "text": " y"}])
        self.assertEqual(r["single"], [
            {"type": "text", "text": "run "},
            {"type": "code", "text": "make test"},
            {"type": "text", "text": " ok"}])
        self.assertEqual(r["unclosed"], [
            {"type": "text", "text": "``lonely and "},
            {"type": "code", "text": "x"}])
        self.assertEqual(r["longerNoClose"], [
            {"type": "text", "text": "``a``` b"}])
        self.assertEqual(r["inBold"], [
            {"type": "strong", "children": [
                {"type": "text", "text": "run "},
                {"type": "code", "text": "a `b` c"}]}])

    def test_span_masking_table_panel_speech(self):
        r = self._run()
        self.assertEqual(r["tableRows"],
                         [["``a|b``", "or"]])
        self.assertEqual(r["tableCell"],
                         [{"type": "code", "text": "a|b"}])
        # Reference/footnote forms inside the span stay
        # code; their unused definitions stay visible.
        self.assertEqual(r["refInCode"][0]["type"],
                         "paragraph")
        self.assertIn("``[docs][d]``",
                      r["refInCode"][0]["text"])
        self.assertTrue(any(
            "[d]: https://example.com" in b.get("text", "")
            for b in r["refInCode"]))
        self.assertFalse(any(
            b["type"] == "footnotes"
            for b in r["footInCode"]))
        self.assertIn("``claim[^1]``",
                      r["footInCode"][0]["text"])
        hrefs = [item["href"] for item in r["panel"]]
        self.assertEqual(hrefs,
                         ["https://shown.example/x"])
        self.assertEqual(r["inlineParts"], [
            {"text": "use ", "code": False},
            {"text": "a `b` c", "code": True},
            {"text": " then ", "code": False},
            {"text": "go", "code": True}])
        self.assertIn("a b c", r["speech"])
        self.assertNotIn("`", r["speech"])


if __name__ == "__main__":
    unittest.main()
