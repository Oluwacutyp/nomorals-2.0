"""Devon web lazy quote / list continuation.

Before: a wrapped quote or list item whose continuation
line dropped the ``>`` / indent marker (the lazy form
models and people both emit) fragmented into quote +
stray paragraph + quote, or list + stray paragraph +
list -- an ordered list even restarted as a second list.

After: a paragraph-continuation line with no marker
stays inside the open quote (alerts and nested quotes
included) or the last list item, while a blank line, a
heading, a rule, a fence, a table or another block
start still ends the block exactly as before.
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
class LazyContinuationTests(unittest.TestCase):
    def test_lazy_continuation_both_uis(self):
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
const blocks = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    "\nfunction stampParts() { return null; }" +
    ";return {parseRichBlocks, parseRichInline," +
    " extractEntryLinks, readAloudSpeechText};")();
  const cases = {
    lazyQuote: "> first quoted line\n" +
      "continuation of quote\n> second quoted\n\nafter",
    lazyQuotePara: "> para one\n>\n> para two\n" +
      "lazy tail\n\nafter",
    lazyAlert: "> [!NOTE]\n> watch this\n" +
      "lazy alert tail\n\nafter",
    lazyNested: "> outer words\n> > deep words\n" +
      "lazy deep tail\n> outer again\n\nafter",
    lazyList: "- first item\ncontinuation of item\n" +
      "- second item\n\nafter",
    lazyOrdered: "1. first\ncontinuation\n2. second",
    lazyTask: "- [ ] todo item\nwrapped detail\n" +
      "- [x] done item",
    lazyLink: "> see [docs](https://example.com/x)\n" +
      "and [more](https://example.com/y) here",
    blankEnds: "> quoted\n\noutside words",
    headingEnds: "> quoted\n## Heading\n\nbody",
    ruleEnds: "> quoted\n---\nbody",
    listBlankEnds: "- item\n\noutside words\n- other",
    listHeadingEnds: "- item\n## Heading\n\nbody",
    otherListEnds: "- item\n1. ordered\n\nbody",
    quoteListEnds: "> quoted\n- item one\n- item two",
    listQuoteEnds: "- item\n> quoted words",
    fenceEnds: "> quoted\n```\ncode\n```",
    tableEnds: "- item\n| a | b |\n|---|---|\n| 1 | 2 |",
    closedParaNoLazy: "> ## Quoted head\n" +
      "outside words",
    alertMarkerOnly: "> [!NOTE]\noutside words"
  };
  const o = {};
  Object.keys(cases).forEach(function (k) {
    o[k] = {
      blocks: f.parseRichBlocks(cases[k]),
      links: f.extractEntryLinks(cases[k]),
      speech: f.readAloudSpeechText(cases[k])
    };
  });
  return o;
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1],
                         "both UIs must agree")
        o = results[0]

        def types(case):
            return [b["type"] for b in o[case]["blocks"]]

        # Lazy quote: one quote, then the after paragraph.
        self.assertEqual(types("lazyQuote"),
                         ["quote", "paragraph"])
        self.assertEqual(
            o["lazyQuote"]["blocks"][0]["text"],
            "first quoted line\ncontinuation of quote\n"
            "second quoted")
        self.assertIn("continuation of quote",
                      o["lazyQuote"]["speech"])
        # Second paragraph of a quote takes its lazy tail.
        self.assertEqual(types("lazyQuotePara"),
                         ["quote", "paragraph"])
        self.assertEqual(
            o["lazyQuotePara"]["blocks"][0]["text"],
            "para one\n\npara two\nlazy tail")
        # Alerts keep their lazy tail inside the alert.
        self.assertEqual(types("lazyAlert"),
                         ["alert", "paragraph"])
        self.assertEqual(
            o["lazyAlert"]["blocks"][0]["text"],
            "watch this\nlazy alert tail")
        # Nested quote: the lazy line joins the outer
        # quote text so the inner quote can claim it.
        self.assertEqual(types("lazyNested"),
                         ["quote", "paragraph"])
        self.assertIn("lazy deep tail",
                      o["lazyNested"]["blocks"][0]["text"])
        # Lazy list: one list, continuation in item one.
        self.assertEqual(types("lazyList"),
                         ["list", "paragraph"])
        items = o["lazyList"]["blocks"][0]["items"]
        self.assertEqual(
            [it["text"] for it in items],
            ["first item\ncontinuation of item",
             "second item"])
        # Ordered list stays one list, start preserved.
        self.assertEqual(types("lazyOrdered"), ["list"])
        ordered = o["lazyOrdered"]["blocks"][0]
        self.assertTrue(ordered["ordered"])
        self.assertEqual(ordered["start"], 1)
        self.assertEqual(
            [it["text"] for it in ordered["items"]],
            ["first\ncontinuation", "second"])
        # Task items keep state and their wrapped detail.
        task_items = o["lazyTask"]["blocks"][0]["items"]
        self.assertEqual(len(task_items), 2)
        self.assertEqual(task_items[0]["text"],
                         "todo item\nwrapped detail")
        self.assertFalse(task_items[0]["checked"])
        self.assertTrue(task_items[1]["checked"])
        # Links on the lazy line still list, in order.
        self.assertEqual(types("lazyLink"), ["quote"])
        self.assertEqual(
            sorted(x["href"] for x in o["lazyLink"]["links"]),
            ["https://example.com/x",
             "https://example.com/y"])
        # A blank line still ends quote and list.
        self.assertEqual(types("blankEnds"),
                         ["quote", "paragraph"])
        self.assertEqual(types("listBlankEnds"),
                         ["list", "paragraph", "list"])
        # Block starts are never swallowed as lazy text.
        self.assertEqual(types("headingEnds"),
                         ["quote", "heading", "paragraph"])
        self.assertEqual(types("ruleEnds"),
                         ["quote", "rule", "paragraph"])
        self.assertEqual(types("listHeadingEnds"),
                         ["list", "heading", "paragraph"])
        self.assertEqual(types("otherListEnds"),
                         ["list", "list", "paragraph"])
        self.assertEqual(types("quoteListEnds"),
                         ["quote", "list"])
        self.assertEqual(types("listQuoteEnds"),
                         ["list", "quote"])
        self.assertNotIn(
            "```", o["fenceEnds"]["blocks"][0].get("text", ""))
        self.assertEqual(types("tableEnds"),
                         ["list", "table"])
        # No open paragraph, no lazy claim: a quote that
        # ends on a heading, or a bare alert marker,
        # leaves the next line outside.
        self.assertEqual(types("closedParaNoLazy"),
                         ["quote", "paragraph"])
        self.assertEqual(
            o["closedParaNoLazy"]["blocks"][1]["text"],
            "outside words")
        self.assertEqual(types("alertMarkerOnly"),
                         ["alert", "paragraph"])
        self.assertEqual(
            o["alertMarkerOnly"]["blocks"][1]["text"],
            "outside words")


if __name__ == "__main__":
    unittest.main()
