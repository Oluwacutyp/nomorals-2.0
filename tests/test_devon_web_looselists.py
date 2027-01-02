"""Devon web loose lists and list-item blocks.

Before: a list written loose -- blank lines between
items, the shape models commonly emit -- fragmented
into one list per item in both UIs, an indented
continuation paragraph, quote, table or details fold
detached from its item and split the list around it,
and a fenced block inside an item stayed literal
inline words instead of a code block.

After: blank lines between same-kind items keep one
list (ordered start and task state kept, nested items
included), indented continuation blocks stay inside
their item and render as rich blocks there, and a
paragraph after a blank line that is not indented
still ends the list. Raw text is unmutated.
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
class LooseListTests(unittest.TestCase):
    def test_loose_lists_both_uis(self):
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
        for marker in ("code-render", "rich-render",
                       "links-panel", "code-panel"):
            self.assertEqual(
                _grab(JS, "/* %s:start" % marker,
                      "/* %s:end */" % marker),
                _grab(CONSOLE, "/* %s:start" % marker,
                      "/* %s:end */" % marker),
                "%s block must be identical" % marker)
        # The item renderer must hand block-shaped item
        # text to the block renderer in both UIs.
        for source in (JS, CONSOLE):
            self.assertTrue(
                "appendRichBlocks(li, item.text" in source,
                "item renderer uses block rendering")
        script = r"""
const blocks = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    ";return {parseRichBlocks, extractEntryCode," +
    " extractEntryLinks, readAloudSpeechText};")();
  const loose = "- one\n\n- two\n\npara";
  const task = "- [ ] one\n\n- [x] two\n\nDone";
  const ordered = "3. one\n\n4. two\n\npara";
  const nested = "- outer\n  - inner\n\n" +
    "  - inner2\n\n- outer2";
  const cont = "- one [a](https://example.com)\n\n" +
    "  more [b](https://example.org)\n\n- two";
  const quote = "- item\n  > quoted " +
    "[docs](https://example.com)\n- second";
  const fence = "- run:\n  ```js\n" +
    "  fetch(\"https://example.com/x\")\n  ```\n- next";
  const table = "- item\n\n  | A | B |\n" +
    "  |---|---|\n  | 1 | 2 |\n\n- second";
  const details = "- item\n\n" +
    "  <details><summary>S</summary>hidden" +
    "</details>\n\n- second";
  const ended = "- one\n\nNot part\n\n- two";
  const tight = "- one\n- two";
  const shape = function (text) {
    return f.parseRichBlocks(text).map(function (b) {
      return {type: b.type, ordered: !!b.ordered,
        start: b.start || 0, text: b.text || "",
        items: (b.items || []).map(function (it) {
          return {level: it.level, text: it.text,
            task: !!it.task, checked: !!it.checked};
        })};
    });
  };
  return {
    loose: shape(loose), task: shape(task),
    ordered: shape(ordered), nested: shape(nested),
    cont: shape(cont), quote: shape(quote),
    fence: shape(fence), table: shape(table),
    details: shape(details), ended: shape(ended),
    tight: shape(tight),
    contLinks: f.extractEntryLinks(cont),
    fenceCode: f.extractEntryCode(fence),
    fenceLinks: f.extractEntryLinks(fence),
    fenceSpeech: f.readAloudSpeechText(fence),
    quoteSpeech: f.readAloudSpeechText(quote),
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

        self.assertEqual(
            [b["type"] for b in got["loose"]],
            ["list", "paragraph"])
        self.assertEqual(
            [it["text"] for it in got["loose"][0]["items"]],
            ["one", "two"])
        self.assertEqual(
            [b["type"] for b in got["task"]],
            ["list", "paragraph"])
        self.assertEqual(
            [(it["task"], it["checked"])
             for it in got["task"][0]["items"]],
            [(True, False), (True, True)])
        self.assertEqual(len(got["ordered"]), 2)
        self.assertTrue(got["ordered"][0]["ordered"])
        self.assertEqual(got["ordered"][0]["start"], 3)
        self.assertEqual(
            [it["text"]
             for it in got["ordered"][0]["items"]],
            ["one", "two"])
        self.assertEqual(len(got["nested"]), 1)
        self.assertEqual(
            [(it["level"], it["text"])
             for it in got["nested"][0]["items"]],
            [(0, "outer"), (1, "inner"),
             (1, "inner2"), (0, "outer2")])

        self.assertEqual(len(got["cont"]), 1)
        self.assertIn("more [b](https://example.org)",
                      got["cont"][0]["items"][0]["text"])
        self.assertIn("\n\n",
                      got["cont"][0]["items"][0]["text"])
        self.assertEqual(
            [link["label"] for link in got["contLinks"]],
            ["a", "b"])

        self.assertEqual(len(got["quote"]), 1)
        self.assertIn("> quoted",
                      got["quote"][0]["items"][0]["text"])
        self.assertIn("quoted docs", got["quoteSpeech"])

        self.assertEqual(len(got["fence"]), 1)
        self.assertIn("```js",
                      got["fence"][0]["items"][0]["text"])
        self.assertEqual(got["fenceCode"], [{
            "lang": "js",
            "code": 'fetch("https://example.com/x")'}])
        self.assertEqual(got["fenceLinks"], [])
        self.assertIn("Code block skipped",
                      got["fenceSpeech"])
        self.assertNotIn("fetch", got["fenceSpeech"])

        self.assertEqual(len(got["table"]), 1)
        self.assertIn("| A | B |",
                      got["table"][0]["items"][0]["text"])
        self.assertEqual(len(got["details"]), 1)
        self.assertIn("<details>",
                      got["details"][0]["items"][0]["text"])

        # An unindented paragraph still ends the list,
        # and the next item starts a fresh one.
        self.assertEqual(
            [b["type"] for b in got["ended"]],
            ["list", "paragraph", "list"])
        self.assertEqual(
            [it["text"] for it in got["tight"][0]["items"]],
            ["one", "two"])


if __name__ == "__main__":
    unittest.main()
