"""Devon web composer formatting bar.

Before: replies render bold/italic/strikethrough/code and
the composer can preview that rendering, but making any of
it meant typing raw markdown punctuation by hand — on a
phone keyboard, ** and ~~ are buried symbol layers, so in
practice drafts went out unformatted. No format button or
wrap logic existed in either UI.

After: Bold / Italic / Strikethrough / Code buttons beside
Preview in both UIs (Ctrl/Cmd+B and Ctrl/Cmd+I too). They
wrap the selection in the markers the renderer already
understands, unwrap when already wrapped, and with no
selection insert the pair with the cursor between them.
The draft is never sent; preview, draft saving and slash
state refresh through the same composer-written path.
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
HTML = (ROOT / "web/vercel/index.html").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


@unittest.skipUnless(shutil.which("node"), "node required")
class FormatBarTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* format-bar:start.*?"
            r"/\* format-bar:end \*/", source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_wrap_plan_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure format block must be identical")
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {formatWrapPlan};")();
  const p = f.formatWrapPlan;
  return {
    bold: p("hello world", 6, 11, "bold"),
    italic: p("hello world", 0, 5, "italic"),
    strike: p("old price", 0, 3, "strike"),
    code: p("run ls now", 4, 6, "code"),
    unwrapIn: p("a **bold** c", 2, 10, "bold"),
    unwrapOut: p("a **bold** c", 4, 8, "bold"),
    unwrapItalic: p("a *soft* c", 3, 7, "italic"),
    boldNotItalic: p("a **bold** c", 4, 8, "italic"),
    empty: p("hello ", 6, 6, "bold"),
    emptyPair: p("hello ****", 8, 8, "bold"),
    codeTick: p("a b`c d", 2, 5, "code"),
    unwrapCode: p("a `b` c", 2, 5, "code"),
    junkKind: p("hello", 0, 5, "rainbow"),
    junkText: p(null, 0, 0, "bold"),
    junkRange: p("hello", 4, 2, "bold"),
    junkBounds: p("hello", 0, 99, "bold"),
    junkFloat: p("hello", 0.5, 2, "bold"),
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for r in json.loads(proc.stdout):
            self.assertEqual(r["bold"], {
                "text": "hello **world**",
                "start": 8, "end": 13})
            self.assertEqual(r["italic"], {
                "text": "*hello* world",
                "start": 1, "end": 6})
            self.assertEqual(r["strike"], {
                "text": "~~old~~ price",
                "start": 2, "end": 5})
            self.assertEqual(r["code"], {
                "text": "run `ls` now",
                "start": 5, "end": 7})
            # Already wrapped unwraps, markers inside the
            # selection or immediately outside it alike.
            self.assertEqual(r["unwrapIn"], {
                "text": "a bold c", "start": 2, "end": 6})
            self.assertEqual(r["unwrapOut"], {
                "text": "a bold c", "start": 2, "end": 6})
            self.assertEqual(r["unwrapItalic"], {
                "text": "a soft c", "start": 2, "end": 6})
            # Bold markers are not an italic wrap: italic
            # wraps inside them instead of eating one star.
            self.assertEqual(r["boldNotItalic"], {
                "text": "a ***bold*** c",
                "start": 5, "end": 9})
            # No selection inserts the pair, cursor between;
            # again inside the empty pair removes it.
            self.assertEqual(r["empty"], {
                "text": "hello ****",
                "start": 8, "end": 8})
            self.assertEqual(r["emptyPair"], {
                "text": "hello ", "start": 6, "end": 6})
            # A backtick inside the selection cannot ride
            # a code span; a whole code span unwraps.
            self.assertIsNone(r["codeTick"])
            self.assertEqual(r["unwrapCode"], {
                "text": "a b c", "start": 2, "end": 3})
            self.assertIsNone(r["junkKind"])
            self.assertIsNone(r["junkText"])
            self.assertIsNone(r["junkRange"])
            self.assertIsNone(r["junkBounds"])
            self.assertIsNone(r["junkFloat"])

    def test_wiring_both_uis(self):
        for kind in ("bold", "italic", "strike", "code"):
            self.assertIn(
                'data-format="%s"' % kind, HTML)
            self.assertIn(
                'data-format="%s"' % kind, CONSOLE)
        self.assertIn('aria-label="Formatting"', HTML)
        self.assertIn('aria-label="Formatting"', CONSOLE)
        # Vercel wiring applies the plan and refreshes the
        # composer through the shared written path.
        self.assertIn("function applyFormat(kind)", JS)
        self.assertIn("formatWrapPlan(input.value", JS)
        self.assertIn("slashComposerWritten();", JS)
        self.assertIn('key === "b" ? "bold" : "italic"', JS)
        # Console twin.
        self.assertIn("function applyFormat(kind)", CONSOLE)
        self.assertIn("formatWrapPlan(input.value", CONSOLE)
        self.assertIn('key==="b"?"bold":"italic"', CONSOLE)


if __name__ == "__main__":
    unittest.main()
