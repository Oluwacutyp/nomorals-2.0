"""Devon web code rendering: fenced blocks + inline code + copy.

Before: neither web UI parsed code at all — a fenced block in a
Devon reply rendered as raw backticks in a plain bubble, with no
language label, no horizontal scroll for long lines and no copy
button, and inline code was indistinguishable from prose.

After: both UIs split fenced blocks and inline code out of the
raw reply text with an identical pure parser, render blocks as a
labelled horizontally scrolling <pre> with a Copy button (honest
copied/failed feedback), and style inline code. Nodes are built
from textContent/text nodes only, so markup in a reply stays
inert words; the raw text is never mutated, so transcript
search, export and reply quotes still see exactly what Devon
sent, and clearing a search highlight restores the code blocks.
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
class CodeRenderLogicTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* code-render:start.*?"
            r"/\* code-render:end \*/", source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure code-render block must be identical")
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {codeLang, parseCodeSegments, parseInlineCode," +
    " codeBlockLabel, copyFeedbackText};")();
  return {
    fenced: f.parseCodeSegments(
      "Here:\\n```python\\nprint('<hi>')\\n" +
      "x = 1  # long\\n```\\nDone `now`."),
    unclosed: f.parseCodeSegments("```js\\nlet a = 1;"),
    plain: f.parseCodeSegments("just words\\nno code"),
    empty: f.parseCodeSegments(""),
    garbage: f.parseCodeSegments(null),
    badLang: f.parseCodeSegments(
      "```<script>alert(1)</script>\\nx\\n```"),
    tildeFence: f.parseCodeSegments("~~~\\nx\\n~~~"),
    inline: f.parseInlineCode("run `make test` then `go` ok"),
    inlineNone: f.parseInlineCode("no ticks here"),
    inlineUnclosed: f.parseInlineCode("a `lonely tick"),
    inlineMarkup: f.parseInlineCode("`<img onerror=x>`"),
    langOk: f.codeLang("Python"),
    langCxx: f.codeLang("c++"),
    langBad: f.codeLang("<b>"),
    langEmpty: f.codeLang(""),
    labelLang: f.codeBlockLabel("rust"),
    labelNone: f.codeBlockLabel(""),
    copyOk: f.copyFeedbackText(true),
    copyFail: f.copyFeedbackText(false),
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        self.assertEqual(r["fenced"], [
            {"type": "text", "text": "Here:"},
            {"type": "code", "lang": "python",
             "code": "print('<hi>')\nx = 1  # long"},
            {"type": "text", "text": "Done `now`."},
        ])
        self.assertEqual(r["unclosed"], [
            {"type": "code", "lang": "js", "code": "let a = 1;"}])
        self.assertEqual(r["plain"], [
            {"type": "text", "text": "just words\nno code"}])
        self.assertEqual(r["empty"],
                         [{"type": "text", "text": ""}])
        self.assertEqual(r["garbage"],
                         [{"type": "text", "text": ""}])
        # A markup "language" is refused, never rendered as-is.
        self.assertEqual(r["badLang"][0]["lang"], "")
        self.assertEqual(r["badLang"][0]["code"], "x")
        # A tilde fence is a fence (audit146).
        self.assertEqual(r["tildeFence"], [
            {"type": "code", "lang": "", "code": "x"}])
        self.assertEqual(r["inline"], [
            {"text": "run ", "code": False},
            {"text": "make test", "code": True},
            {"text": " then ", "code": False},
            {"text": "go", "code": True},
            {"text": " ok", "code": False},
        ])
        self.assertEqual(r["inlineNone"],
                         [{"text": "no ticks here", "code": False}])
        self.assertEqual(r["inlineUnclosed"],
                         [{"text": "a `lonely tick", "code": False}])
        self.assertEqual(r["inlineMarkup"],
                         [{"text": "<img onerror=x>", "code": True}])
        self.assertEqual(r["langOk"], "python")
        self.assertEqual(r["langCxx"], "c++")
        self.assertEqual(r["langBad"], "")
        self.assertEqual(r["langEmpty"], "")
        self.assertEqual(r["labelLang"], "rust")
        self.assertEqual(r["labelNone"], "code")
        self.assertEqual(r["copyOk"], "Copied")
        self.assertIn("Copy failed", r["copyFail"])

    def test_wiring_both_uis(self):
        # Vercel UI: rich render in chatAdd, search-clear restores
        # it, copy uses clipboard with an honest fallback, and no
        # reply text is ever assigned through innerHTML.
        self.assertIn("renderRichText(body, text)", JS)
        self.assertIn(
            "renderRichText(e._body, e._displayText)", JS)
        self.assertIn("chat-codeblock-copy", JS)
        self.assertIn("chat-inline-code", JS)
        self.assertIn("navigator.clipboard.writeText", JS)
        self.assertIn("copyFeedbackText(ok)", JS)
        self.assertNotIn("body.innerHTML", JS)
        self.assertNotIn("_body.innerHTML", JS)
        for cls in (".chat-codeblock", ".chat-codeblock-pre",
                    ".chat-inline-code"):
            self.assertIn(cls, CSS)
        self.assertIn("overflow-x: auto", CSS)
        # Console UI: same wiring, raw display text preserved for
        # search/export/quote, search-clear restores rich render.
        self.assertIn("renderRichText(body,displayText)", CONSOLE)
        self.assertIn("{value:displayText,configurable:true}",
                      CONSOLE)
        self.assertIn(
            "renderRichText(e._body,e._displayText)", CONSOLE)
        self.assertIn("codeblockcopy", CONSOLE)
        self.assertIn("inlinecode", CONSOLE)
        self.assertIn("navigator.clipboard.writeText", CONSOLE)
        self.assertNotIn("body.innerHTML", CONSOLE)
        self.assertIn(".codeblockpre{", CONSOLE)
        self.assertIn("overflow-x:auto", CONSOLE)
        # Raw-text consumers are untouched: search fields, export
        # and quote labels still read the entry's raw text.
        self.assertIn("entrySearchFields", JS)
        self.assertIn("entrySearchFields", CONSOLE)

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
