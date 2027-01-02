"""Devon web collapsible details sections.

Before: a reply carrying a collapsible section the way
models commonly emit it -- "<details><summary>Full log
</summary> ... </details>" -- rendered as literal angle
tags in both UIs, the summary was never a tap target and
the long body could not be folded away.

After: a block-level details section becomes a real
collapsible block (summary as the tappable heading, body
rendered as rich blocks inside, "open" honoured, nested
sections fold independently). Attributes other than
"open" are dropped, never carried to the DOM; an unclosed
section stays literal words instead of swallowing the
rest of the reply; code-span copies stay literal.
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


def _grab(source, start, end):
    match = re.search(re.escape(start) + r".*?" +
                      re.escape(end), source, re.S)
    assert match, start
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class DetailsTests(unittest.TestCase):
    def test_details_blocks_both_uis(self):
        rich = [_grab(JS, "/* rich-render:start",
                      "/* rich-render:end */"),
                _grab(CONSOLE, "/* rich-render:start",
                      "/* rich-render:end */")]
        self.assertEqual(rich[0], rich[1],
                         "rich-render block must be identical")
        script = r"""
const rich = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = rich.map(function (block) {
  const f = new Function(block +
    ";return {parseRichBlocks, parseRichInline};")();
  const shape = function (blocks) {
    return blocks.map(function (b) {
      return {type: b.type, text: b.text || "",
        summary: b.summary || "",
        open: !!b.open,
        items: (b.items || []).map(function (it) {
          return it.text; })};
    });
  };
  const basic = f.parseRichBlocks(
    "Intro\n\n<details>\n<summary>Full log</summary>\n\n" +
    "line one\n\n- a\n- b\n\n</details>\n\nDone");
  const det = basic.filter(function (b) {
    return b.type === "details"; })[0] || {};
  return {
    basic: shape(basic),
    basicBody: shape(f.parseRichBlocks(det.text || "")),
    openAttr: shape(f.parseRichBlocks(
      "<details open><summary>Why</summary>" +
      "because **yes**</details>")),
    noSummary: shape(f.parseRichBlocks(
      "<details>\nhidden words\n</details>")),
    nested: shape(f.parseRichBlocks(
      "<details><summary>Outer</summary>\n" +
      "<details><summary>Inner</summary>\n" +
      "deep\n</details>\n</details>")),
    attrs: shape(f.parseRichBlocks(
      '<details onclick="evil()" class="x">' +
      "<summary><b>Bold</b> head</summary>body</details>")),
    unclosed: shape(f.parseRichBlocks(
      "<details>\n<summary>Never closed</summary>\n" +
      "rest of reply")),
    code: shape(f.parseRichBlocks(
      "`<details>` shown as code")),
    midPara: shape(f.parseRichBlocks(
      "words <details><summary>x</summary>y</details> " +
      "more words")),
    summaryInline: f.parseRichInline("**Log** `v2`")
      .map(function (t) { return t.type; }),
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(rich),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for got in json.loads(proc.stdout):
            kinds = [b["type"] for b in got["basic"]]
            self.assertEqual(
                kinds, ["paragraph", "details", "paragraph"],
                "details section is one block between paras")
            det = got["basic"][1]
            self.assertEqual(det["summary"], "Full log")
            self.assertFalse(det["open"])
            self.assertNotIn("<details>", det["text"])
            self.assertNotIn("</details>", det["text"])
            self.assertNotIn("<summary>", det["text"])
            body_kinds = [b["type"]
                          for b in got["basicBody"]]
            self.assertEqual(body_kinds,
                             ["paragraph", "list"],
                             "body renders as rich blocks")
            self.assertEqual(got["basicBody"][1]["items"],
                             ["a", "b"])

            opened = got["openAttr"][0]
            self.assertEqual(opened["type"], "details")
            self.assertTrue(opened["open"],
                            "open attribute honoured")
            self.assertEqual(opened["summary"], "Why")
            self.assertIn("**yes**", opened["text"])

            bare = got["noSummary"][0]
            self.assertEqual(bare["type"], "details")
            self.assertEqual(bare["summary"], "Details")
            self.assertIn("hidden words", bare["text"])

            outer = got["nested"][0]
            self.assertEqual(outer["type"], "details")
            self.assertEqual(outer["summary"], "Outer")
            self.assertIn("<details>", outer["text"],
                          "inner section kept for recursion")
            self.assertIn("deep", outer["text"])

            attrs = got["attrs"][0]
            self.assertEqual(attrs["type"], "details")
            self.assertFalse(attrs["open"])
            self.assertEqual(attrs["summary"], "Bold head",
                             "summary tags stripped to words")
            self.assertNotIn("onclick", json.dumps(attrs))

            self.assertTrue(
                all(b["type"] != "details"
                    for b in got["unclosed"]),
                "unclosed section stays literal")
            self.assertIn(
                "<details>",
                "".join(b["text"] for b in got["unclosed"]))

            self.assertTrue(
                all(b["type"] != "details"
                    for b in got["code"]),
                "code-span copy stays literal")
            self.assertTrue(
                all(b["type"] != "details"
                    for b in got["midPara"]),
                "mid-paragraph tags stay literal words")
            self.assertIn("strong", got["summaryInline"])

    def test_details_dom_and_css_both_uis(self):
        blocks = [
            _grab(JS, "function appendRichBlocks", "\n}\n"),
            _grab(CONSOLE, "function appendRichBlocks",
                  "\n}\n"),
        ]
        self.assertEqual(blocks[0], blocks[1],
                         "appendRichBlocks must be identical")
        for needle in (
                'b.type === "details"',
                'document.createElement("details")',
                'document.createElement("summary")',
                "det.open = !!b.open;",
                "appendRichBlocks(det, b.text, prefix,"):
            self.assertIn(needle, blocks[0])
        self.assertIn(".chat-rich-details", CSS)
        self.assertIn(".chat-rich-summary", CSS)
        self.assertIn(".richdetails", CONSOLE)
        self.assertIn(".richsummary", CONSOLE)


if __name__ == "__main__":
    unittest.main()
