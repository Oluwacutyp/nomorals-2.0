"""Devon web rich text: links, emphasis, lists, headings, quotes.

Before: neither web UI rendered rich text — links, **bold**,
lists, headings and blockquotes in a Devon reply showed as raw
markdown punctuation in a plain bubble (only code rendered).

After: both UIs parse rich text with an identical pure parser
and build nodes from textContent/text nodes only, so markup in
a reply stays inert words. Only http/https hrefs become links
(rel="noopener noreferrer"); javascript:, data: and other
schemes stay literal words. Code segments are split out first
and render untouched, and the raw text is never mutated, so
transcript search, export and reply quotes still see exactly
what Devon sent.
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
class RichTextLogicTests(unittest.TestCase):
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
    ";return {safeRichHref, parseRichInline, parseRichBlocks};")();
  return {
    blocks: f.parseRichBlocks(
      "# Title\\n\\nHello **bold** and *em*.\\n\\n" +
      "- one\\n- two\\n  - nested\\n\\n" +
      "3. third\\n4. fourth\\n\\n> quoted **words**\\n> more\\n\\n" +
      "---\\n\\nplain tail"),
    headingLevels: f.parseRichBlocks("## Two\\n###### Six\\n#nospace"),
    paraBreak: f.parseRichBlocks("line one\\nline two\\n\\nnext"),
    listContinuation: f.parseRichBlocks("- item\\n  continued\\n- two"),
    empty: f.parseRichBlocks(""),
    garbage: f.parseRichBlocks(null),
    inline: f.parseRichInline(
      "a **bold _em_ end** b *it* c __strong__ d _under_ e"),
    codeFirst: f.parseRichInline("run `**not bold**` now"),
    mdLink: f.parseRichInline(
      "see [the **docs**](https://example.com/a?b=1) ok"),
    bareLink: f.parseRichInline(
      "go https://example.com/path. then (https://x.io/a) end"),
    jsLink: f.parseRichInline("[click](javascript:alert)"),
    dataLink: f.parseRichInline("[x](data:text/html,hi)"),
    markup: f.parseRichInline("<img src=x onerror=alert(1)> **<b>**"),
    snake: f.parseRichInline("use snake_case_name here"),
    unclosed: f.parseRichInline("a **lonely and *single"),
    escaped: f.parseRichInline("not \\\\*em\\\\* here"),
    hrefOk: f.safeRichHref("https://example.com/a?b=1#c"),
    hrefHttp: f.safeRichHref("http://localhost:8080/x"),
    hrefJs: f.safeRichHref("javascript:alert(1)"),
    hrefData: f.safeRichHref("data:text/html;base64,AAAA"),
    hrefProtoRel: f.safeRichHref("//example.com/x"),
    hrefQuote: f.safeRichHref('https://example.com/"onclick="x'),
    hrefSpace: f.safeRichHref("https://example.com/a b"),
    hrefCreds: f.safeRichHref("https://user:pass@example.com/"),
    hrefEmpty: f.safeRichHref(""),
    hrefGarbage: f.safeRichHref(null),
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
        self.assertEqual(r["blocks"], [
            {"type": "heading", "level": 1, "text": "Title",
             "anchor": "title"},
            {"type": "paragraph",
             "text": "Hello **bold** and *em*."},
            {"type": "list", "ordered": False, "start": 1,
             "items": [{"level": 0, "text": "one"},
                       {"level": 0, "text": "two"},
                       {"level": 1, "text": "nested"}]},
            {"type": "list", "ordered": True, "start": 3,
             "items": [{"level": 0, "text": "third"},
                       {"level": 0, "text": "fourth"}]},
            {"type": "quote", "text": "quoted **words**\nmore"},
            {"type": "rule"},
            {"type": "paragraph", "text": "plain tail"},
        ])
        self.assertEqual(r["headingLevels"], [
            {"type": "heading", "level": 2, "text": "Two",
             "anchor": "two"},
            {"type": "heading", "level": 6, "text": "Six",
             "anchor": "six"},
            {"type": "paragraph", "text": "#nospace"},
        ])
        self.assertEqual(r["paraBreak"], [
            {"type": "paragraph", "text": "line one\nline two"},
            {"type": "paragraph", "text": "next"},
        ])
        self.assertEqual(
            r["listContinuation"][0]["items"][0]["text"],
            "item\ncontinued")
        self.assertEqual(r["empty"], [])
        self.assertEqual(r["garbage"], [])
        self.assertEqual(r["inline"], [
            {"type": "text", "text": "a "},
            {"type": "strong", "children": [
                {"type": "text", "text": "bold "},
                {"type": "em", "children": [
                    {"type": "text", "text": "em"}]},
                {"type": "text", "text": " end"}]},
            {"type": "text", "text": " b "},
            {"type": "em", "children": [
                {"type": "text", "text": "it"}]},
            {"type": "text", "text": " c "},
            {"type": "strong", "children": [
                {"type": "text", "text": "strong"}]},
            {"type": "text", "text": " d "},
            {"type": "em", "children": [
                {"type": "text", "text": "under"}]},
            {"type": "text", "text": " e"},
        ])
        # Inline code wins: markers inside ticks stay literal.
        self.assertEqual(r["codeFirst"], [
            {"type": "text", "text": "run "},
            {"type": "code", "text": "**not bold**"},
            {"type": "text", "text": " now"},
        ])
        self.assertEqual(r["mdLink"][1], {
            "type": "link", "href": "https://example.com/a?b=1",
            "children": [
                {"type": "text", "text": "the "},
                {"type": "strong", "children": [
                    {"type": "text", "text": "docs"}]}]})
        bare = [t for t in r["bareLink"] if t["type"] == "link"]
        self.assertEqual([t["href"] for t in bare],
                         ["https://example.com/path",
                          "https://x.io/a"])
        # Unsafe schemes never become links; literal words remain.
        for key in ("jsLink", "dataLink"):
            self.assertTrue(all(
                t["type"] == "text" for t in r[key]), key)
        self.assertIn("javascript:alert",
                      "".join(t["text"] for t in r["jsLink"]))
        # Unsafe markup degrades to inert words (the
        # onerror handler is dropped, never carried);
        # emphasis around it still parses.
        self.assertEqual(r["markup"][0], {
            "type": "text", "text": "Image"})
        self.assertNotIn("onerror",
                         json.dumps(r["markup"]))
        self.assertIn("strong", [x["type"]
                                 for x in r["markup"]])
        self.assertEqual(r["snake"], [
            {"type": "text", "text": "use snake_case_name here"}])
        self.assertTrue(all(
            t["type"] == "text" for t in r["unclosed"]))
        self.assertEqual(r["escaped"], [
            {"type": "text", "text": "not *em* here"}])
        self.assertEqual(r["hrefOk"],
                         "https://example.com/a?b=1#c")
        self.assertEqual(r["hrefHttp"],
                         "http://localhost:8080/x")
        # A space inside a destination (angle form,
        # quoted HTML href) percent-encodes whole,
        # audit198; it no longer refuses.
        self.assertEqual(r["hrefSpace"],
                         "https://example.com/a%20b")
        for key in ("hrefJs", "hrefData", "hrefProtoRel",
                    "hrefQuote", "hrefCreds",
                    "hrefEmpty", "hrefGarbage"):
            self.assertEqual(r[key], "", key)

    def test_wiring_both_uis(self):
        # Vercel UI: rich blocks inside renderRichText, code
        # segments untouched, safe anchors, no innerHTML.
        self.assertIn(
            'appendRichBlocks(body, seg.text, "chat-rich-",', JS)
        self.assertIn("parseCodeSegments(text)", JS)
        self.assertIn('a.rel = "noopener noreferrer"', JS)
        self.assertIn('a.target = "_blank"', JS)
        self.assertIn(
            "decodeRichEntities(linkDest.href)", JS)
        self.assertNotIn("body.innerHTML", JS)
        self.assertNotIn("_body.innerHTML", JS)
        for cls in (".chat-rich-paragraph", ".chat-rich-heading",
                    ".chat-rich-quote", ".chat-rich-list",
                    ".chat-rich-link"):
            self.assertIn(cls, CSS)
        # Console UI: same wiring and classes.
        self.assertIn(
            'appendRichBlocks(body,seg.text,"rich","inlinecode")',
            CONSOLE)
        self.assertIn('a.rel = "noopener noreferrer"', CONSOLE)
        self.assertNotIn("body.innerHTML", CONSOLE)
        for cls in (".richparagraph{", ".richheading{",
                    ".richquote{", ".richlist{", ".richlink{"):
            self.assertIn(cls, CONSOLE)
        # Raw-text consumers untouched.
        self.assertIn("entrySearchFields", JS)
        self.assertIn("entrySearchFields", CONSOLE)
        self.assertIn("{value:displayText,configurable:true}",
                      CONSOLE)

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
