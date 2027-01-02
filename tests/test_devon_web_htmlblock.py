"""Devon web block-level HTML.

Before: block HTML a model copies from a web page --
<h1>, <p>, <ul><li>, <blockquote>, <table>, <div> --
rendered as literal tag soup in one paragraph in both
UIs (audit144 covered only the inline subset), and
read-aloud spoke <script> contents aloud.

After: a safe block subset converts to the same blocks
as markdown -- headings, paragraphs, lists (nested,
ordered start, checkbox tasks), quotes, tables,
definition lists, rules, figure captions -- with every
attribute dropped except a list start. Script/style
contents are dropped in render and speech. Prose that
merely mentions a block tag, and block tags inside a
code span, stay literal; inline HTML, the links panel
and raw text are unchanged.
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
class HtmlBlockTests(unittest.TestCase):
    def test_block_html_renders_both_uis(self):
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
    ";return {parseRichBlocks, parseRichInline," +
    " extractEntryLinks, readAloudSpeechText};")();
  function shape(bs) {
    return bs.map(function (b) {
      if (b.type === "list") return ["list", b.ordered,
        b.start, b.items.map(function (i) {
          return [i.level, i.text, !!i.task,
            !!i.checked]; })];
      if (b.type === "table") return ["table",
        b.header, b.rows];
      if (b.type === "deflist") return ["deflist",
        b.items];
      return [b.type, b.level || 0, b.text || ""];
    });
  }
  const doc = "<h1>Title</h1>\n" +
    "<p>First <b>para</b>.</p><p>Second.</p>";
  const list = "<ul><li>one</li><li>two" +
    "<ul><li>inner</li></ul></li></ul>";
  const ordered = '<ol start="3"><li>three</li>' +
    "<li>four</li></ol>";
  const tasks = "<ul><li><input type=\"checkbox\" " +
    "checked> done</li><li><input type='checkbox'>" +
    " todo</li></ul>";
  const quote = "<blockquote><p>Wise <b>words</b></p>" +
    "<p>Second</p></blockquote><p>After</p>";
  const table = "<table><thead><tr><th>Name</th>" +
    "<th>Score</th></tr></thead><tbody>" +
    "<tr><td>Ada | A</td><td>9</td></tr>" +
    "<tr><td>Bo</td><td>7</td></tr></tbody></table>";
  const noHead = "<table><tr><td>a</td><td>b</td>" +
    "</tr><tr><td>c</td><td>d</td></tr></table>";
  const div = '<div class="card" onclick="evil()">' +
    "<h2>Head</h2><p>Body " +
    '<a href="https://example.com">link</a></p>' +
    "<hr><p>Tail</p></div>";
  const scripted = "<p>Safe</p>" +
    "<script>alert(1)</" + "script>" +
    "<style>.x{color:red}</style><p>After</p>";
  const dl = "<dl><dt>Term</dt><dd>Meaning</dd></dl>";
  const fig = "<figure>" +
    '<img src="https://img.example/c.png" ' +
    'alt="chart"><figcaption>Caption</figcaption>' +
    "</figure>";
  const prose = "Use the <p> tag for a paragraph " +
    "and </p> to close it.";
  const codeSpan = "`<p>hi</p>` is code";
  const mixedCode = "<p>Real</p>\n\n`<div>x</div>` code";
  return {
    doc: shape(f.parseRichBlocks(doc)),
    list: shape(f.parseRichBlocks(list)),
    ordered: shape(f.parseRichBlocks(ordered)),
    tasks: shape(f.parseRichBlocks(tasks)),
    quote: shape(f.parseRichBlocks(quote)),
    quoteInner: shape(f.parseRichBlocks(
      f.parseRichBlocks(quote)[0].text)),
    table: shape(f.parseRichBlocks(table)),
    noHead: shape(f.parseRichBlocks(noHead)),
    div: shape(f.parseRichBlocks(div)),
    divLinks: f.extractEntryLinks(div),
    scripted: shape(f.parseRichBlocks(scripted)),
    scriptSpeech: f.readAloudSpeechText(scripted),
    scriptLinks: f.extractEntryLinks(
      "<script><a href=\"https://evil.example\">" +
      "x</a></" + "script> hi"),
    dl: shape(f.parseRichBlocks(dl)),
    fig: shape(f.parseRichBlocks(fig)),
    prose: shape(f.parseRichBlocks(prose)),
    codeSpan: shape(f.parseRichBlocks(codeSpan)),
    mixedCode: shape(f.parseRichBlocks(mixedCode)),
    liPara: shape(f.parseRichBlocks(
      "<ul><li><p>First</p><p>Second</p></li>" +
      "<li>next</li></ul>")),
    caption: shape(f.parseRichBlocks(
      "<table><caption>Cap</caption><tr><th>A</th>" +
      "</tr><tr><td>1</td></tr></table>")),
    inlineStill: f.parseRichInline(
      "Go <b>bold</b> now").map(function (t) {
        return t.type; }),
  };
});
console.log(JSON.stringify(out));
"""
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertEqual(out[0], out[1], "both UIs agree")
        got = out[0]
        self.assertEqual(got["doc"], [
            ["heading", 1, "Title"],
            ["paragraph", 0, "First <b>para</b>."],
            ["paragraph", 0, "Second."]])
        self.assertEqual(got["list"], [["list", False, 1, [
            [0, "one", False, False],
            [0, "two", False, False],
            [1, "inner", False, False]]]])
        self.assertEqual(got["ordered"],
                         [["list", True, 3, [
                             [0, "three", False, False],
                             [0, "four", False, False]]]])
        self.assertEqual(got["tasks"], [["list", False, 1, [
            [0, "done", True, True],
            [0, "todo", True, False]]]])
        self.assertEqual(got["quote"][0][0], "quote")
        self.assertEqual(got["quote"][1],
                         ["paragraph", 0, "After"])
        self.assertEqual(got["quoteInner"], [
            ["paragraph", 0, "Wise <b>words</b>"],
            ["paragraph", 0, "Second"]])
        self.assertEqual(got["table"], [[
            "table", ["Name", "Score"],
            [["Ada | A", "9"], ["Bo", "7"]]]])
        self.assertEqual(got["noHead"][0][0], "table")
        self.assertEqual(got["noHead"][0][2],
                         [["a", "b"], ["c", "d"]])
        self.assertEqual(got["div"], [
            ["heading", 2, "Head"],
            ["paragraph", 0,
             'Body <a href="https://example.com">link</a>'],
            ["rule", 0, ""],
            ["paragraph", 0, "Tail"]])
        self.assertEqual(got["divLinks"], [{
            "href": "https://example.com",
            "label": "link"}])
        self.assertEqual(got["scripted"], [
            ["paragraph", 0, "Safe"],
            ["paragraph", 0, "After"]])
        self.assertNotIn("alert", got["scriptSpeech"])
        self.assertNotIn("color", got["scriptSpeech"])
        self.assertEqual(got["scriptLinks"], [])
        self.assertEqual(got["dl"], [["deflist", [
            {"terms": ["Term"], "defs": ["Meaning"]}]]])
        self.assertEqual(got["fig"], [
            ["paragraph", 0,
             '<img src="https://img.example/c.png" '
             'alt="chart">'],
            ["paragraph", 0, "Caption"]])
        self.assertEqual(got["prose"], [[
            "paragraph", 0,
            "Use the <p> tag for a paragraph "
            "and </p> to close it."]])
        self.assertEqual(got["codeSpan"], [[
            "paragraph", 0, "`<p>hi</p>` is code"]])
        self.assertEqual(got["mixedCode"], [
            ["paragraph", 0, "Real"],
            ["paragraph", 0, "`<div>x</div>` code"]])
        self.assertEqual(got["liPara"],
                         [["list", False, 1, [
                             [0, "First  Second ",
                              False, False],
                             [0, "next", False, False]]]])
        self.assertEqual(got["caption"], [
            ["paragraph", 0, "Cap"],
            ["table", ["A"], [["1"]]]])
        self.assertIn("strong", got["inlineStill"])


if __name__ == "__main__":
    unittest.main()
