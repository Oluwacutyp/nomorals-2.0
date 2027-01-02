"""Devon web read-aloud maths.

Before: maths rendered as readable symbols, but
read-aloud spoke the raw TeX and its delimiters --
"energy $E=mc^2$ here", "$$. x^2. $$" for a display
block, "(E=mc^2)" for the \\(...\\) form -- in
paragraphs, headings, quotes, lists, details,
footnotes, definition lists, tables and link labels
alike.

After: speech speaks the maths the way it renders,
with scripts named, while currency, code spans,
escaped dollars, unclosed forms and spoiler-hidden
maths stay exactly as they were, and a destination
or title carrying maths never leaks into speech.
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
class SpeechMathTests(unittest.TestCase):
    def test_speech_math_both_uis(self):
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
    ";return {parseRichBlocks, extractEntryLinks," +
    " readAloudSpeechText};")();
  const cases = {
    inline: "energy $E=mc^2$ here",
    double: "energy $$E=mc^2$$ here",
    paren: "energy \\(E=mc^2\\) here",
    display: "before\n\n$$\nx^2 + y^2 = z^2\n$$\n\nafter",
    bracket: "before\n\n\\[\nE=mc^2\n\\]\n\nafter",
    frac: "half is $\\frac{1}{2}$ of it",
    greek: "angle $\\alpha + \\beta$ sum",
    sqrt: "root $\\sqrt{x}$ end",
    sub: "term $a_{n+1}$ next",
    heading: "## Energy $E=mc^2$ basics",
    quote: "> formula $x^2$ quoted",
    list: "- formula $x^2$ listed",
    details: "<details><summary>Proof</summary>\n\n" +
      "$$\nx^2\n$$\n\n</details>",
    footnote: "text[^1]\n\n[^1]: formula $x^2$ noted",
    deflist: "Term\n: formula $x^2$ defined",
    table: "| Formula |\n|---|\n| $x^2$ |",
    label: "[$x^2$ docs](https://example.com) end",
    currency: "cost $5 and $10 total",
    currencyMath: "cost $5, formula $x^2$ end",
    code: "`$x^2$` literal and $y^2$ maths",
    escaped: "\\$x^2$ literal",
    unclosed: "formula $x^2 end",
    empty: "a $$ b",
    spoiler: "||secret $x^2$ end|| shown",
    title: "[docs](https://example.com " +
      "\"$secret^2$\") end",
    dest: "[docs](https://example.com/$secret$) end",
    refTitle: "[docs][d] end\n\n" +
      "[d]: https://example.com \"$secret^2$\"",
    norm: "||norm $\\|v\\|$ hidden|| shown",
    abs: "value $|x|$ end"
  };
  const o = {};
  Object.keys(cases).forEach(function (k) {
    o[k] = {
      speech: f.readAloudSpeechText(cases[k]),
      links: f.extractEntryLinks(cases[k])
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

        def speech(key):
            return o[key]["speech"]

        # Inline forms speak the rendered maths, with
        # the script named, never the delimiters.
        for key in ("inline", "double", "paren"):
            self.assertEqual(
                speech(key),
                "energy E=mc squared here", key)
        self.assertEqual(
            speech("display"),
            "before. x squared + y squared = z squared."
            " after")
        self.assertEqual(
            speech("bracket"),
            "before. E=mc squared. after")
        self.assertIn("(1)⁄(2)", speech("frac"))
        self.assertNotIn("frac", speech("frac"))
        self.assertNotIn("$", speech("frac"))
        self.assertIn("α", speech("greek"))
        self.assertIn("β", speech("greek"))
        self.assertNotIn("alpha", speech("greek"))
        self.assertIn("√(x)", speech("sqrt"))
        self.assertEqual(
            speech("sub"), "term a sub n+1 next")
        # Every container speaks maths the same way.
        self.assertEqual(
            speech("heading"),
            "Energy E=mc squared basics")
        self.assertIn("x squared", speech("quote"))
        self.assertIn("x squared", speech("list"))
        self.assertIn("x squared", speech("details"))
        self.assertNotIn("$$", speech("details"))
        self.assertIn(
            "Footnote 1: formula x squared noted",
            speech("footnote"))
        self.assertIn("x squared", speech("deflist"))
        self.assertIn("x squared", speech("table"))
        self.assertEqual(
            speech("label"), "x squared docs end")
        # Currency, code, escapes and unclosed forms
        # stay exactly as rendered.
        self.assertEqual(
            speech("currency"), "cost $5 and $10 total")
        self.assertEqual(
            speech("currencyMath"),
            "cost $5, formula x squared end")
        self.assertEqual(
            speech("code"),
            "$x^2$ literal and y squared maths")
        self.assertEqual(
            speech("escaped"), "$x^2$ literal")
        self.assertEqual(
            speech("unclosed"), "formula $x^2 end")
        self.assertEqual(speech("empty"), "a $$ b")
        # Spoiler-hidden maths never speaks, even
        # when the TeX itself carries pipes.
        self.assertEqual(
            speech("spoiler"), "Spoiler hidden. shown")
        self.assertEqual(
            speech("norm"), "Spoiler hidden. shown")
        self.assertNotIn("secret", speech("spoiler"))
        self.assertEqual(speech("abs"), "value |x| end")
        # A destination or title carrying maths is
        # consumed whole and never leaks.
        for key in ("title", "dest"):
            self.assertEqual(speech(key), "docs end", key)
        self.assertEqual(speech("refTitle"), "docs end.")
        for key in ("title", "dest", "refTitle"):
            self.assertNotIn("secret", speech(key), key)


if __name__ == "__main__":
    unittest.main()
