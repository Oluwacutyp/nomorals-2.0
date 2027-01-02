"""Devon web per-block text direction (audit95).

Before: audit79/88/93 gave the message body one
direction from the first strong character of the
whole message, and every rich block inside it --
paragraph, heading, quote, list item, table cell --
inherited that single direction. A mixed message
(English paragraph, then Arabic paragraph, or the
reverse) rendered the second paragraph on the wrong
side with end punctuation and numbers at the wrong
end; a list mixing English and Hebrew items and a
table mixing English and Arabic cells did the same.

After: appendRichBlocks (identical in both UIs)
paints each block's direction from its own words
through applyTextDir -- paragraph/heading/quote
node, each list item, each table cell. Blocks with
no strong character name no direction and inherit,
so neutral text never flips. Code blocks and the
table wrap stay pinned LTR as before; only the
cell's own words take their direction.
"""
import json
import pathlib
import re
import shutil
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
PY = (ROOT / "nomorals/social/chat/web.py").read_text()


def _grab(source, start, end):
    match = re.search(re.escape(start) + r".*?" +
                      re.escape(end), source, re.S)
    assert match, start
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class BlockDirTests(unittest.TestCase):
    def test_wiring_identical_both_uis(self):
        blocks = [
            _grab(JS, "function appendRichBlocks", "\n}\n"),
            _grab(PY, "function appendRichBlocks", "\n}\n"),
        ]
        self.assertEqual(blocks[0], blocks[1],
                         "appendRichBlocks must be identical")
        for needle in (
                "applyTextDir(li, item.text);",
                "applyTextDir(td, cell);",
                "applyTextDir(node, b.text);"):
            self.assertIn(needle, blocks[0])

    def test_per_block_direction_both_uis(self):
        sources = []
        for source in (JS, PY):
            sources.append(
                _grab(source, "/* textdir:start",
                      "/* textdir:end */") + "\n" +
                _grab(source, "/* rich-render:start",
                      "/* rich-render:end */") + "\n" +
                _grab(source, "function appendRichInline",
                      "\n}\n") + "\n" +
                _grab(source, "function appendRichBlocks",
                      "\n}\n"))
        script = r"""
const sources = JSON.parse(require("fs").readFileSync(0, "utf8"));
function makeNode(tag) {
  return { tag: tag, children: [], style: {},
    className: "", dir: undefined,
    appendChild: function (c) { this.children.push(c); },
    removeAttribute: function (n) {
      if (n === "dir") this.dir = undefined; } };
}
const out = sources.map(function (src) {
  const document = {
    createElement: makeNode,
    createTextNode: function (t) {
      return { tag: "#text", text: t, children: [] }; } };
  const f = new Function("document", src +
    ";function applyTextDir(node, text) {" +
    "  if (!node) return;" +
    "  var dir = textDirPlan(text);" +
    "  if (dir) node.dir = dir;" +
    "  else if (node.removeAttribute)" +
    "    node.removeAttribute('dir'); }" +
    ";return appendRichBlocks;")(document);
  function render(text) {
    const root = makeNode("div");
    f(root, text, "rich", "inlinecode");
    return root;
  }
  function dirs(node, tag, acc) {
    acc = acc || [];
    node.children.forEach(function (c) {
      if (c.tag === tag)
        acc.push(c.dir === undefined ? null : c.dir);
      dirs(c, tag, acc); });
    return acc;
  }
  const mixed = render("Hello world\n\n\u0645\u0631\u062d\u0628\u0627");
  const mixedRev = render("\u0645\u0631\u062d\u0628\u0627\n\nHello world");
  const head = render("# \u0645\u0631\u062d\u0628\u0627\n\nHello");
  const list = render("- Hello\n- \u05e9\u05dc\u05d5\u05dd");
  const table = render(
    "| Name | \u0627\u0644\u0627\u0633\u0645 |\n" +
    "| --- | --- |\n| Ada | \u0644\u064a\u0644\u0649 |");
  const quote = render("> \u0645\u0631\u062d\u0628\u0627\n\nHello");
  const neutral = render("123 !!!\n\nHello");
  return {
    mixed: dirs(mixed, "p"),
    mixedRev: dirs(mixedRev, "p"),
    head: dirs(head, "h1"),
    headPara: dirs(head, "p"),
    list: dirs(list, "li"),
    th: dirs(table, "th"),
    td: dirs(table, "td"),
    quote: dirs(quote, "blockquote"),
    quotePara: dirs(quote, "p"),
    neutral: dirs(neutral, "p"),
  };
});
console.log(JSON.stringify(out));
"""
        # The console page is a Python string: its JS
        # escapes are doubled in the file. Undo that
        # for the extracted console source only.
        sources[1] = sources[1].replace("\\\\", "\\")
        result = subprocess.run(
            ["node", "-e", script], input=json.dumps(sources),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertEqual(out[0], out[1],
                         "both UIs must agree")
        got = out[0]
        self.assertEqual(got["mixed"], ["ltr", "rtl"])
        self.assertEqual(got["mixedRev"], ["rtl", "ltr"])
        self.assertEqual(got["head"], ["rtl"])
        self.assertEqual(got["headPara"], ["ltr"])
        self.assertEqual(got["list"], ["ltr", "rtl"])
        self.assertEqual(got["th"], ["ltr", "rtl"])
        self.assertEqual(got["td"], ["ltr", "rtl"])
        self.assertEqual(got["quote"], ["rtl"])
        self.assertEqual(got["quotePara"], ["rtl", "ltr"])
        self.assertEqual(got["neutral"], [None, "ltr"])


if __name__ == "__main__":
    unittest.main()
