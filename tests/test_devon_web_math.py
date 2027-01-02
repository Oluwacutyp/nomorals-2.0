"""Devon web math (LaTeX) rendering.

Before: a reply carrying maths the way models commonly emit
it -- "$E = mc^2$", "$$\\frac{a}{b}$$", "\\(\\alpha\\)" --
rendered as literal dollar signs and backslash soup in both
UIs, so the formula Devon meant to show was never readable
as maths.

After: inline $...$ / \\(...\\) and display $$...$$ / \\[...\\]
become math tokens/blocks rendered as readable maths
(Greek and operator symbols, fractions, roots, super- and
subscripts) with the original TeX kept as the accessible
label. Currency ("$5 and $10"), code-span and escaped
copies, and an unclosed display stay literal words.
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
class MathTests(unittest.TestCase):
    def _extract(self, source, name):
        match = re.search(
            r"/\* " + name + r":start.*?"
            r"/\* " + name + r":end \*/", source, re.S)
        self.assertIsNotNone(match, name)
        return match.group(0)

    def test_math_both_uis(self):
        rich = [self._extract(JS, "rich-render"),
                self._extract(CONSOLE, "rich-render")]
        self.assertEqual(rich[0], rich[1],
                         "rich-render block must be identical")
        script = """
const rich = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = rich.map(function (block) {
  const f = new Function(block +
    ";return {parseRichInline, parseRichBlocks};")();
  const flat = function (toks) {
    const out = [];
    (toks || []).forEach(function (t) {
      out.push({type: t.type, text: t.text || "",
        tex: t.tex || "",
        parts: (t.parts || []).map(function (p) {
          return {type: p.type, text: p.text}; })});
      flat(t.children).forEach(function (k) {
        out.push(k); });
    });
    return out;
  };
  const render = function (s) {
    const blocks = f.parseRichBlocks(s);
    const toks = [];
    blocks.forEach(function (b) {
      if (b.type !== "math") {
        flat(f.parseRichInline(b.text || ""))
          .forEach(function (t) { toks.push(t); });
      }
    });
    return {blocks: blocks.map(function (b) {
      return {type: b.type, text: b.text || "",
        tex: b.tex || "",
        parts: (b.parts || []).map(function (p) {
          return {type: p.type, text: p.text}; })}; }),
      toks: toks};
  };
  return {
    inline: render("energy $E = mc^2$ done"),
    frac: render(
      "$\\\\frac{a+b}{2} + \\\\sqrt{x} + " +
      "\\\\alpha \\\\le \\\\infty$"),
    scripts: render("$x_i^{2n} + a_{max}$"),
    display: render("before\\n\\n$$\\\\pi r^2$$\\n\\nafter"),
    multiline: render("$$\\n\\\\frac{1}{2}\\n$$"),
    bracket: render("\\\\[x + y\\\\]"),
    paren: render("angle \\\\(\\\\beta\\\\) here"),
    currency: render("costs $5 and $10 total"),
    range: render("a $5-$10 range"),
    code: render("`$x^2$` literal"),
    escaped: render("\\\\$x$ literal"),
    sets: render(
      "$x \\\\in \\\\mathbb{R}, \\\\text{for all} y$"),
    funcs: render("$\\\\sin(x) + \\\\log y$"),
    bold: render("**$x^2$**"),
    unclosed: render("$$\\nx + y")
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
            def maths(key):
                return [t for t in got[key]["toks"]
                        if t["type"] == "math"]

            def words(key):
                return "".join(
                    t["text"] for t in got[key]["toks"]
                    if t["type"] == "text")

            def blocks(key, kind):
                return [b for b in got[key]["blocks"]
                        if b["type"] == kind]

            # Inline maths: readable text, superscript part,
            # original TeX kept, no dollar signs left.
            self.assertEqual(len(maths("inline")), 1)
            self.assertEqual(maths("inline")[0]["text"],
                             "E = mc2")
            self.assertEqual(maths("inline")[0]["tex"],
                             "E = mc^2")
            self.assertIn(
                {"type": "sup", "text": "2"},
                maths("inline")[0]["parts"])
            self.assertNotIn("$", words("inline"))
            # Fractions, roots, Greek and operators.
            self.assertEqual(
                maths("frac")[0]["text"],
                "(a+b)\u2044(2) + \u221a(x) + "
                "\u03b1 \u2264 \u221e")
            # Sub- and superscript groups.
            self.assertEqual(
                [(p["type"], p["text"])
                 for p in maths("scripts")[0]["parts"]
                 if p["type"] != "text"],
                [("sub", "i"), ("sup", "2n"),
                 ("sub", "max")])
            # Display maths is its own block between the
            # paragraphs, single- or multi-line, $$ or \[.
            self.assertEqual(
                [b["type"] for b in got["display"]["blocks"]],
                ["paragraph", "math", "paragraph"])
            self.assertEqual(
                blocks("display", "math")[0]["text"],
                "\u03c0 r2")
            self.assertIn(
                {"type": "sup", "text": "2"},
                blocks("display", "math")[0]["parts"])
            self.assertEqual(
                blocks("multiline", "math")[0]["text"],
                "(1)\u2044(2)")
            self.assertEqual(
                blocks("bracket", "math")[0]["text"],
                "x + y")
            # \(...\) is inline maths.
            self.assertEqual(maths("paren")[0]["text"],
                             "\u03b2")
            # Currency is never maths.
            self.assertEqual(maths("currency"), [])
            self.assertIn("$5 and $10", words("currency"))
            self.assertEqual(maths("range"), [])
            self.assertIn("$5-$10", words("range"))
            # Code-span and escaped copies stay literal.
            self.assertEqual(maths("code"), [])
            self.assertIn(
                "$x^2$",
                "".join(t["text"] for t in got["code"]["toks"]
                        if t["type"] == "code"))
            self.assertEqual(maths("escaped"), [])
            self.assertIn("$x$ literal", words("escaped"))
            # Blackboard bold and \text words survive.
            self.assertIn("\u211d", maths("sets")[0]["text"])
            self.assertIn("for all",
                          maths("sets")[0]["text"])
            self.assertIn("\u2208", maths("sets")[0]["text"])
            # Function names read as words, not backslashes.
            self.assertEqual(maths("funcs")[0]["text"],
                             "sin(x) + log y")
            # Maths inside bold still resolves.
            self.assertEqual(len(maths("bold")), 1)
            # An unclosed display is not swallowed.
            self.assertEqual(blocks("unclosed", "math"), [])
            self.assertIn(
                "$$",
                "".join(b["text"]
                        for b in got["unclosed"]["blocks"]))

    def test_math_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn("function richTexParts", source)
            self.assertIn('t.type === "math"', source)
            self.assertIn('b.type === "math"', source)
            self.assertIn('prefix + "math"', source)
            self.assertIn('prefix + "math-block"', source)
        self.assertIn(".chat-rich-math {", CSS)
        self.assertIn(".chat-rich-math-block", CSS)
        self.assertIn(".richmath{", CONSOLE)
        self.assertIn(".richmath-block{", CONSOLE)


if __name__ == "__main__":
    unittest.main()
