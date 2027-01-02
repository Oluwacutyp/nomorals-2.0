"""Devon web indented code blocks.

Before: code written the classic markdown way -- four
spaces of indent after a blank line, the shape docs and
models still emit for commands and snippets -- rendered
as a plain paragraph in both UIs with no code block and
no Copy button, links inside it listed in the links
panel and autolinked as if they were prose, read-aloud
spoke the code line by line, and the code panel never
listed it.

After: an indented block after a blank line (or at the
start, tab form included, blank lines inside kept,
extra indent preserved) is a real code segment in both
UIs, so render, Copy, code panel, links panel and
speech all agree it is code. It never interrupts a
paragraph, a list-marker first line stays a nested
list, and indented continuations of a list item,
footnote, reference definition or definition list stay
with their owner instead of becoming code.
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
class IndentedCodeTests(unittest.TestCase):
    def test_indented_code_both_uis(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join([
                _grab(source, "/* code-render:start",
                      "/* code-render:end */"),
                _grab(source, "/* code-panel:start",
                      "/* code-panel:end */"),
                _grab(source, "/* rich-render:start",
                      "/* rich-render:end */"),
                _grab(source, "/* links-panel:start",
                      "/* links-panel:end */"),
                _grab(source, "function readAloudSpeechText",
                      "\n}\n"),
            ]))
        for name in ("code-render", "code-panel",
                     "rich-render", "links-panel"):
            self.assertEqual(
                _grab(JS, "/* " + name + ":start",
                      "/* " + name + ":end */"),
                _grab(CONSOLE, "/* " + name + ":start",
                      "/* " + name + ":end */"),
                name + " block must be identical")
        self.assertEqual(
            _grab(JS, "function readAloudSpeechText",
                  "\n}\n"),
            _grab(CONSOLE, "function readAloudSpeechText",
                  "\n}\n"),
            "read-aloud must be identical")
        script = r"""
const blocks = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    "\nfunction stampParts() { return null; }" +
    ";return {parseRichBlocks, parseCodeSegments," +
    " extractEntryLinks, extractEntryCode," +
    " readAloudSpeechText};")();
  const cases = {
    top: "Run this:\n\n    npm install\n" +
      "    npm test\n\nDone.",
    topLink: "Example:\n\n" +
      "    curl https://example.com/api\n" +
      "    [docs](https://example.com/docs)\n\nDone.",
    atStart: "    x = 1\n    y = 2\n\ntext",
    blankInside: "Intro:\n\n    line one\n\n" +
      "    line two\n\nAfter",
    extraIndent: "Intro:\n\n    def f():\n" +
      "        return 1\n\nAfter",
    tabCode: "Intro:\n\n\tcode tab\n\tline2\n\nAfter",
    headingThen: "## Setup\n\n    make build\n\ntext",
    quoteCode: "> quoted\n>\n>     code in quote\n" +
      ">\n> tail",
    inItem: "- step one\n\n        npm install\n\n" +
      "- step two",
    interruptPara: "para words\n" +
      "    not code continuation\nmore",
    threeSpaces: "Intro:\n\n   three spaces\n\nAfter",
    nestedListBlank: "- one\n\n" +
      "    - sub after blank\n- two",
    listThenCode: "- one\n- two\n\n" +
      "    code after list\n\ntext",
    footnotePara: "Text[^1]\n\n[^1]: first para\n\n" +
      "    second para\n\nAfter",
    refTitleIndent: "See [docs][d]\n\n" +
      "[d]: https://example.com\n\n" +
      "    \"Not code title\"",
    fenceIndent: "Intro:\n\n    ```python\n" +
      "    x = 1\n\nAfter",
    trailingBlanks: "Intro:\n\n    only line\n\n\n" +
      "After words"
  };
  const o = {};
  Object.keys(cases).forEach(function (k) {
    const t = cases[k];
    o[k] = {
      segs: f.parseCodeSegments(t),
      blocks: f.parseRichBlocks(t),
      links: f.extractEntryLinks(t),
      code: f.extractEntryCode(t),
      speech: f.readAloudSpeechText(t)
    };
  });
  return o;
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        both = json.loads(proc.stdout)
        self.assertEqual(both[0], both[1],
                         "both UIs must agree")
        o = both[0]

        def code_segs(key):
            return [s for s in o[key]["segs"]
                    if s["type"] == "code"]

        # The classic shape is a real code segment,
        # listed in the code panel, skipped by speech.
        self.assertEqual(code_segs("top"), [{
            "type": "code", "lang": "",
            "code": "npm install\nnpm test"}])
        self.assertEqual(
            [c["code"] for c in o["top"]["code"]],
            ["npm install\nnpm test"])
        self.assertIn("Code block skipped.",
                      o["top"]["speech"])
        self.assertNotIn("npm install",
                         o["top"]["speech"])

        # Links inside indented code never list or
        # speak, exactly like fenced code.
        self.assertEqual(o["topLink"]["links"], [])
        self.assertNotIn("example.com",
                         o["topLink"]["speech"])
        self.assertEqual(
            code_segs("topLink")[0]["code"],
            "curl https://example.com/api\n"
            "[docs](https://example.com/docs)")

        # Start of message, blank lines inside, extra
        # indent preserved, tab form, after a heading.
        self.assertEqual(code_segs("atStart")[0]["code"],
                         "x = 1\ny = 2")
        self.assertEqual(
            code_segs("blankInside")[0]["code"],
            "line one\n\nline two")
        self.assertEqual(
            code_segs("extraIndent")[0]["code"],
            "def f():\n    return 1")
        self.assertEqual(code_segs("tabCode")[0]["code"],
                         "code tab\nline2")
        self.assertEqual(
            code_segs("headingThen")[0]["code"],
            "make build")

        # Indented code inside a quote is masked for
        # speech and listed by the code panel.
        self.assertNotIn("code in quote",
                         o["quoteCode"]["speech"])
        self.assertEqual(
            [c["code"] for c in o["quoteCode"]["code"]],
            ["code in quote"])

        # Code inside a list item stays with the item
        # at segment level; the item text keeps the
        # indented block for the item render recursion.
        self.assertEqual(code_segs("inItem"), [])
        items = o["inItem"]["blocks"][0]["items"]
        self.assertIn("npm install", items[0]["text"])

        # Never interrupts a paragraph; three spaces
        # is not code.
        self.assertEqual(code_segs("interruptPara"), [])
        self.assertIn("not code continuation",
                      o["interruptPara"]["speech"])
        self.assertEqual(code_segs("threeSpaces"), [])

        # A list-marker first line stays a nested
        # list, and code-shaped indent after a list
        # stays with the last item.
        self.assertEqual(code_segs("nestedListBlank"),
                         [])
        self.assertEqual(
            o["nestedListBlank"]["blocks"][0]["items"][1]
            ["level"], 2)
        self.assertEqual(code_segs("listThenCode"), [])

        # Footnote and reference continuations are
        # not code.
        self.assertEqual(code_segs("footnotePara"), [])
        self.assertEqual(code_segs("refTitleIndent"),
                         [])

        # An indented fence keeps its existing shape.
        self.assertEqual(code_segs("fenceIndent"), [])

        # Trailing blank lines are not swallowed into
        # the code.
        self.assertEqual(
            code_segs("trailingBlanks")[0]["code"],
            "only line")
        self.assertIn("After words",
                      o["trailingBlanks"]["speech"])


if __name__ == "__main__":
    unittest.main()
