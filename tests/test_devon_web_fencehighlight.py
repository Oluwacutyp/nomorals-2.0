"""Devon web fence highlight / line-number metadata.

Before: ```` ```python {1,3-4} ```` and
```` ```python showLineNumbers ```` rendered as a plain
code block -- the lines Devon pointed at were dropped
in both UIs and in the code panel, so "look at line 3"
pointed at nothing.

After: highlight ranges ({1,3-4}, hl_lines=, highlight=),
line-number flags (showLineNumbers, linenos, pandoc
.numberLines) and a start line ride the segment to the
rendered rows (highlighted line spans, CSS-counter line
numbers that never enter the copied code), the code
panel label, and an aria summary; junk metadata is
ignored, ranges are capped, plain blocks are unchanged,
Copy still copies the exact code, and raw text is
unmutated.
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
CSS = (ROOT / "web/vercel/styles.css").read_text()


def _grab(source, start, end):
    match = re.search(re.escape(start) + r".*?" +
                      re.escape(end), source, re.S)
    assert match, start
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class FenceHighlightTests(unittest.TestCase):
    def test_fence_highlight_both_uis(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join([
                _grab(source, "/* code-render:start",
                      "/* code-render:end */"),
                _grab(source, "/* rich-render:start",
                      "/* rich-render:end */"),
                _grab(source, "/* links-panel:start",
                      "/* links-panel:end */"),
                _grab(source, "/* code-panel:start",
                      "/* code-panel:end */"),
                _grab(source, "function readAloudSpeechText",
                      "\n}\n"),
            ]))
        for name in ("code-render", "rich-render",
                     "links-panel", "code-panel"):
            self.assertEqual(
                _grab(JS, "/* " + name + ":start",
                      "/* " + name + ":end */"),
                _grab(CONSOLE, "/* " + name + ":start",
                      "/* " + name + ":end */"),
                name + " block must be identical")
        # Render wiring: rows + aria summary in both UIs,
        # line/hl CSS in both stylesheets.
        for source in (JS, CONSOLE):
            self.assertTrue("codeLineRows(seg)" in source)
            self.assertTrue("codeBlockAriaLabel(seg)" in source)
        self.assertTrue(".chat-codeblock-line" in CSS)
        self.assertTrue(".chat-codeblock-hl" in CSS)
        self.assertTrue(".codeblockline" in CONSOLE)
        self.assertTrue(".codeblockhl" in CONSOLE)
        script = r"""
const blocks = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    "\nfunction stampParts() { return null; }" +
    ";return {parseCodeSegments, extractEntryCode," +
    " extractEntryLinks, codeLineRows," +
    " codeBlockAriaLabel, codeHighlightSummary," +
    " buildCodePanel, codeItemLabel," +
    " readAloudSpeechText};")();
  const body = "a=1\nb=2\nc=3\nd=4";
  const cases = {
    hl: "```python {1,3-4}\n" + body + "\n```",
    hlSpaced: "```python {2, 4}\n" + body + "\n```",
    hlAttached: "```python{2}\n" + body + "\n```",
    hlOnly: "```{2}\n" + body + "\n```",
    hlLines: "```python hl_lines=\"1 3\"\n" + body + "\n```",
    hlEq: "```python highlight=2,4\n" + body + "\n```",
    numbers: "```python showLineNumbers\n" + body + "\n```",
    numbersOff: "```python showLineNumbers=false\n" +
      body + "\n```",
    linenos: "```python linenos\n" + body + "\n```",
    linenumsStart: "```python linenums=\"10\"\n" + body +
      "\n```",
    pandoc: "```{.python .numberLines startFrom=\"5\"}\n" +
      body + "\n```",
    startOnly: "```python startLine=7\n" + body + "\n```",
    hlAndTitle: "```python title=\"app.py\" {2}\n" + body +
      "\n```",
    tilde: "~~~rust {2}\nfn a() {}\nfn b() {}\n~~~",
    quoted: "> ```python {1}\n> x=1\n> y=2\n> ```",
    plain: "```python\n" + body + "\n```",
    junk: "```python {0,-3,abc} showLineNumbers=maybe\n" +
      body + "\n```",
    huge: "```python {1-999999}\n" + body + "\n```",
    reversed: "```python {4-2}\n" + body + "\n```",
    beyond: "```python {99}\n" + body + "\n```",
    emptyLine: "```python {2}\na=1\n\nc=3\n```"
  };
  const o = {};
  Object.keys(cases).forEach(function (k) {
    const seg = f.parseCodeSegments(cases[k]);
    o[k] = {
      seg: seg,
      rows: seg.length && seg[0].type === "code"
        ? f.codeLineRows(seg[0]) : null,
      aria: seg.length && seg[0].type === "code"
        ? f.codeBlockAriaLabel(seg[0]) : "",
      code: f.extractEntryCode(cases[k]),
      panel: f.extractEntryLinks(cases[k]),
      speech: f.readAloudSpeechText(cases[k])
    };
  });
  o.summary = f.codeHighlightSummary([1, 3, 4, 6]);
  o.summaryOne = f.codeHighlightSummary([2]);
  o.summaryNone = f.codeHighlightSummary([]);
  const entries = [{ role: "devon", seq: 5, ts: 0,
    id: "e1", text: cases.hl }];
  o.panelAll = f.buildCodePanel(entries, 0, "", "UTC");
  o.itemLabel = o.panelAll.items.length
    ? f.codeItemLabel(o.panelAll.items[0]) : "";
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

        def seg(case):
            return o[case]["seg"][0]

        self.assertEqual(seg("hl"), {
            "type": "code", "lang": "python",
            "code": "a=1\nb=2\nc=3\nd=4",
            "highlight": [1, 3, 4]})
        self.assertEqual(seg("hlSpaced")["highlight"],
                         [2, 4])
        self.assertEqual(seg("hlAttached")["lang"], "python")
        self.assertEqual(seg("hlAttached")["highlight"], [2])
        self.assertEqual(seg("hlOnly")["lang"], "")
        self.assertEqual(seg("hlOnly")["highlight"], [2])
        self.assertEqual(seg("hlLines")["highlight"], [1, 3])
        self.assertEqual(seg("hlEq")["highlight"], [2, 4])
        self.assertEqual(seg("numbers")["lineNumbers"], True)
        self.assertNotIn("highlight", seg("numbers"))
        self.assertNotIn("lineNumbers", seg("numbersOff"))
        self.assertEqual(seg("linenos")["lineNumbers"], True)
        self.assertEqual(seg("linenumsStart")["lineNumbers"],
                         True)
        self.assertEqual(seg("linenumsStart")["startLine"], 10)
        self.assertEqual(seg("pandoc")["lang"], "python")
        self.assertEqual(seg("pandoc")["lineNumbers"], True)
        self.assertEqual(seg("pandoc")["startLine"], 5)
        self.assertEqual(seg("startOnly")["lineNumbers"], True)
        self.assertEqual(seg("startOnly")["startLine"], 7)
        self.assertEqual(seg("hlAndTitle")["title"], "app.py")
        self.assertEqual(seg("hlAndTitle")["highlight"], [2])
        self.assertEqual(seg("tilde")["highlight"], [2])
        self.assertEqual(o["quoted"]["code"][0]["highlight"],
                         [1])
        self.assertEqual(seg("plain"), {
            "type": "code", "lang": "python",
            "code": "a=1\nb=2\nc=3\nd=4"})
        self.assertIsNone(o["plain"]["rows"])
        self.assertNotIn("highlight", seg("junk"))
        self.assertNotIn("lineNumbers", seg("junk"))
        self.assertLessEqual(len(seg("huge")["highlight"]),
                             2000)
        self.assertEqual(seg("reversed")["highlight"],
                         [2, 3, 4])
        self.assertEqual(seg("beyond")["highlight"], [99])
        # Rows: highlight flags, display numbers, exact text.
        self.assertEqual(
            [(r["text"], r["hl"]) for r in o["hl"]["rows"]],
            [("a=1", True), ("b=2", False),
             ("c=3", True), ("d=4", True)])
        self.assertEqual(
            [r["n"] for r in o["hl"]["rows"]],
            [None, None, None, None])
        self.assertEqual(
            [r["n"] for r in o["numbers"]["rows"]],
            [1, 2, 3, 4])
        self.assertEqual(
            [r["n"] for r in o["linenumsStart"]["rows"]],
            [10, 11, 12, 13])
        self.assertEqual(
            [(r["text"], r["hl"])
             for r in o["emptyLine"]["rows"]],
            [("a=1", False), ("", True), ("c=3", False)])
        # Beyond-the-block highlight still renders rows
        # honestly (no line flagged) rather than vanishing.
        self.assertEqual(
            [r["hl"] for r in o["beyond"]["rows"]],
            [False, False, False, False])
        self.assertIn("lines 1, 3-4 highlighted",
                      o["hl"]["aria"])
        self.assertEqual(o["summary"], "lines 1, 3-4, 6")
        self.assertEqual(o["summaryOne"], "line 2")
        self.assertEqual(o["summaryNone"], "")
        self.assertEqual(o["hl"]["code"][0]["highlight"],
                         [1, 3, 4])
        self.assertEqual(
            o["panelAll"]["items"][0]["highlight"], [1, 3, 4])
        self.assertIn("lines 1, 3-4 highlighted",
                      o["itemLabel"])
        self.assertEqual(o["hl"]["panel"], [])
        self.assertEqual(o["hl"]["speech"],
                         "Code block skipped.")


if __name__ == "__main__":
    unittest.main()
