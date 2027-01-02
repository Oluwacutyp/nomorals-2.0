"""Devon web collapsible details holding a fenced code block.

Before: a reply folding a long log the way models commonly
emit it -- "<details><summary>Full log</summary>" then a
fenced code block then "</details>" -- rendered with the
summary and closing tag as literal paragraph words and the
code unfolded outside any collapsible, because code
segments were split out before the details section was
ever seen. The one body a details section most often
holds could not be folded.

After: a fence inside a closed block-level details
section stays with its section, the section renders as a
real collapsible, and its body renders the fence as a
labelled code block with a Copy button inside the fold.
A fence outside details still splits as before, a details
example inside a top-level fence stays code, an unclosed
section still leaves its fence a plain code block, and
the code panel still lists the folded snippet.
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
class DetailsCodeTests(unittest.TestCase):
    def test_details_code_segments_both_uis(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append(
                _grab(source, "/* code-render:start",
                      "/* code-render:end */") + "\n" +
                _grab(source, "/* code-panel:start",
                      "/* code-panel:end */") + "\n" +
                _grab(source, "/* rich-render:start",
                      "/* rich-render:end */"))
        self.assertEqual(blocks[0], blocks[1],
                         "code/rich blocks must be identical")
        script = r"""
const blocks = JSON.parse(require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {parseCodeSegments, parseRichBlocks," +
    " extractEntryCode};")();
  const segShape = function (segs) {
    return segs.map(function (s) {
      return {type: s.type, lang: s.lang || "",
        code: s.code || "", text: s.text || ""}; });
  };
  const blockShape = function (bs) {
    return bs.map(function (b) {
      return {type: b.type, text: b.text || "",
        summary: b.summary || ""}; });
  };
  const msg = "Intro\n\n<details>\n" +
    "<summary>Full log</summary>\n\n" +
    "```log\nline one\nline two\n```\n\n" +
    "</details>\n\nDone";
  const segs = f.parseCodeSegments(msg);
  const rich = [];
  segs.forEach(function (s) {
    if (s.type === "text") {
      f.parseRichBlocks(s.text).forEach(function (b) {
        rich.push(b); });
    } else {
      rich.push({type: "code-outside", text: s.code});
    }
  });
  const det = rich.filter(function (b) {
    return b.type === "details"; })[0] || {};
  const closeInCode = "Intro\n\n<details>\n" +
    "<summary>Example</summary>\n\n" +
    "```html\n</details>\n```\n\n</details>\n\nDone";
  const cicSegs = f.parseCodeSegments(closeInCode);
  const cicRich = [];
  cicSegs.forEach(function (s) {
    if (s.type === "text") {
      f.parseRichBlocks(s.text).forEach(function (b) {
        cicRich.push(b); });
    } else {
      cicRich.push({type: "code-outside", text: s.code});
    }
  });
  return {
    segs: segShape(segs),
    rich: blockShape(rich),
    bodySegs: segShape(
      f.parseCodeSegments(det.text || "")),
    snippets: f.extractEntryCode(msg),
    outside: segShape(f.parseCodeSegments(
      "words\n\n```js\nlet a = 1;\n```\n\nmore")),
    example: segShape(f.parseCodeSegments(
      "```html\n<details>\n<summary>x</summary>\n" +
      "body\n</details>\n```")),
    unclosed: segShape(f.parseCodeSegments(
      "<details>\n<summary>Never</summary>\n\n" +
      "```log\nstill code\n```\n\nrest")),
    closeInCodeSegs: segShape(cicSegs),
    closeInCodeRich: blockShape(cicRich),
    nested: segShape(f.parseCodeSegments(
      "<details><summary>Outer</summary>\n" +
      "<details><summary>Inner</summary>\n" +
      "```log\ndeep\n```\n</details>\n</details>")),
    midPara: segShape(f.parseCodeSegments(
      "words <details><summary>x</summary>\n" +
      "```log\nplain code\n```\n</details> more")),
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script], input=json.dumps(blocks),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for got in json.loads(proc.stdout):
            self.assertEqual(
                [s["type"] for s in got["segs"]], ["text"],
                "fence inside details stays with section")
            self.assertEqual(
                [b["type"] for b in got["rich"]],
                ["paragraph", "details", "paragraph"],
                "section is one details block")
            det = got["rich"][1]
            self.assertEqual(det["summary"], "Full log")
            self.assertIn("```log", det["text"])
            body_code = [s for s in got["bodySegs"]
                         if s["type"] == "code"]
            self.assertEqual(len(body_code), 1)
            self.assertEqual(body_code[0]["lang"], "log")
            self.assertEqual(body_code[0]["code"],
                             "line one\nline two")
            self.assertEqual(
                got["snippets"],
                [{"lang": "log",
                  "code": "line one\nline two"}],
                "code panel still lists folded snippet")

            self.assertEqual(
                [s["type"] for s in got["outside"]],
                ["text", "code", "text"],
                "fence outside details still splits")
            self.assertEqual(got["outside"][1]["lang"], "js")

            self.assertEqual(
                [s["type"] for s in got["example"]], ["code"],
                "details example in a fence stays code")
            self.assertIn("<details>",
                          got["example"][0]["code"])

            self.assertIn(
                "code",
                [s["type"] for s in got["unclosed"]],
                "unclosed section leaves fence as code")
            unclosed_code = [s for s in got["unclosed"]
                             if s["type"] == "code"][0]
            self.assertEqual(unclosed_code["code"],
                             "still code")

            self.assertEqual(
                [s["type"]
                 for s in got["closeInCodeSegs"]], ["text"],
                "close tag inside code does not end section")
            self.assertEqual(
                [b["type"]
                 for b in got["closeInCodeRich"]],
                ["paragraph", "details", "paragraph"])
            self.assertIn(
                "</details>",
                got["closeInCodeRich"][1]["text"])

            self.assertEqual(
                [s["type"] for s in got["nested"]], ["text"],
                "nested section fence stays folded")
            self.assertEqual(
                [s["type"] for s in got["midPara"]],
                ["text", "code", "text"],
                "mid-paragraph tags do not fold the fence")

    def test_details_code_dom_both_uis(self):
        dom = [_grab(JS, "function appendRichBlocks",
                     "\n}\n"),
               _grab(CONSOLE, "function appendRichBlocks",
                     "\n}\n")]
        self.assertEqual(dom[0], dom[1],
                         "appendRichBlocks must be identical")
        sources = []
        for source in (JS, CONSOLE):
            dom_start = source.index(
                "function copyCodeBlockText")
            dom_end = source.index(
                "\n}\n",
                source.index("function appendRichBlocks")) + 3
            sources.append(
                _grab(source, "/* code-render:start",
                      "/* code-render:end */") + "\n" +
                _grab(source, "/* rich-render:start",
                      "/* rich-render:end */") + "\n" +
                _grab(source, "function appendRichInline",
                      "\n}\n") + "\n" +
                source[dom_start:dom_end])
        script = r"""
const sources = JSON.parse(require("fs").readFileSync(0, "utf8"));
function makeNode(tag) {
  return { tag: tag, children: [], style: {},
    className: "", textContent: "", type: "",
    appendChild: function (c) { this.children.push(c); },
    setAttribute: function (n, v) { this[n] = v; },
    removeAttribute: function () {},
    addEventListener: function () {} };
}
const out = sources.map(function (src, idx) {
  const document = {
    createElement: makeNode,
    createTextNode: function (t) {
      return { tag: "#text", text: t, children: [],
        textContent: t }; } };
  const f = new Function("document", src +
    ";function applyTextDir() {}" +
    ";return appendRichBlocks;")(document);
  const root = makeNode("div");
  const prefix = idx === 0 ? "chat-rich-" : "rich";
  const codeClass = idx === 0 ? "chat-inline-code"
    : "inlinecode";
  f(root,
    "Intro\n\n<details>\n<summary>Full log</summary>\n\n" +
    "```log\nline one\nline two\n```\n\n</details>\n\nDone",
    prefix, codeClass);
  function walk(node, acc) {
    acc.push({tag: node.tag,
      className: node.className || "",
      text: node.tag === "#text" ? node.text
        : (node.children.length ? ""
          : node.textContent || "")});
    (node.children || []).forEach(function (c) {
      walk(c, acc); });
    return acc;
  }
  return walk(root, []);
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script], input=json.dumps(sources),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        trees = json.loads(proc.stdout)
        for idx, tree in enumerate(trees):
            tags = [n["tag"] for n in tree]
            self.assertIn("details", tags)
            self.assertIn("summary", tags)
            self.assertIn("pre", tags,
                          "code block renders inside fold")
            # The pre must sit between summary and the
            # closing Done paragraph in document order.
            self.assertLess(tags.index("summary"),
                            tags.index("pre"))
            code_texts = [n["text"] for n in tree
                          if n["tag"] == "code"]
            self.assertIn("line one\nline two", code_texts)
            classes = [n["className"] for n in tree]
            want = ("chat-codeblock" if idx == 0
                    else "codeblock")
            self.assertIn(want, classes)
            buttons = [n for n in tree
                       if n["tag"] == "button"]
            self.assertTrue(
                any("codeblock" in n["className"] and
                    "copy" in n["className"]
                    for n in buttons),
                "folded code keeps its Copy button")


if __name__ == "__main__":
    unittest.main()
