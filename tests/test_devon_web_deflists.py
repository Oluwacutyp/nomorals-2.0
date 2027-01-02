"""Devon web definition lists.

Before: a glossary reply the way models commonly emit it --
a term line then ": definition" lines (Pandoc / PHP Markdown
Extra) -- rendered as one plain paragraph with literal
leading colons in both UIs, so term and meaning were never
tied together.

After: term(s) followed by ": " definition line(s) become a
real definition-list block (dl/dt/dd), definitions rendered
as rich blocks, several terms/definitions and blank-line
separated entries in one list. A colon line with no term
above it, a time-like line, and code-span copies stay
literal paragraph words.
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
class DefListTests(unittest.TestCase):
    def test_deflist_blocks_both_uis(self):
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
        items: b.items || []};
    });
  };
  return {
    gloss: shape(f.parseRichBlocks(
      "Terms:\n\n**API**\n: A **door** other code knocks on.\n" +
      ": Also the contract behind it.\n\n" +
      "Token\n: A secret word proving who you are.\n\nDone")),
    multiTerm: shape(f.parseRichBlocks(
      "Colour\nColor\n: What light looks like.")),
    tight: shape(f.parseRichBlocks(
      "Alpha\n: first\nBeta\n: second")),
    cont: shape(f.parseRichBlocks(
      "Alpha\n: first line\n  continued **here**\n" +
      "  - a point\n  - another")),
    noTerm: shape(f.parseRichBlocks(": orphan definition")),
    time: shape(f.parseRichBlocks(
      "Meet at\n12:30 sharp please")),
    code: shape(f.parseRichBlocks(
      "`Term`\n`: not a definition`")),
    para: shape(f.parseRichBlocks(
      "Just words\nmore words here")),
    headingTerm: shape(f.parseRichBlocks(
      "# Head\n: not under a heading")),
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
            self.assertEqual(
                [b["type"] for b in got["gloss"]],
                ["paragraph", "deflist", "paragraph"],
                "glossary is one deflist between paras")
            items = got["gloss"][1]["items"]
            self.assertEqual(len(items), 2)
            self.assertEqual(items[0]["terms"], ["**API**"])
            self.assertEqual(
                items[0]["defs"],
                ["A **door** other code knocks on.",
                 "Also the contract behind it."])
            self.assertEqual(items[1]["terms"], ["Token"])
            self.assertEqual(
                items[1]["defs"],
                ["A secret word proving who you are."])

            multi = got["multiTerm"][0]
            self.assertEqual(multi["type"], "deflist")
            self.assertEqual(multi["items"][0]["terms"],
                             ["Colour", "Color"])
            self.assertEqual(multi["items"][0]["defs"],
                             ["What light looks like."])

            tight = got["tight"][0]
            self.assertEqual(tight["type"], "deflist")
            self.assertEqual(
                [it["terms"] for it in tight["items"]],
                [["Alpha"], ["Beta"]])

            cont = got["cont"][0]
            self.assertEqual(cont["type"], "deflist")
            self.assertIn("continued **here**",
                          cont["items"][0]["defs"][0])
            self.assertIn("- a point",
                          cont["items"][0]["defs"][0])

            for name in ("noTerm", "time", "code", "para"):
                self.assertEqual(
                    got[name][0]["type"], "paragraph",
                    name + " stays a plain paragraph")
            self.assertIn(": orphan",
                          got["noTerm"][0]["text"])
            self.assertEqual(
                [b["type"] for b in got["headingTerm"]],
                ["heading", "paragraph"],
                "heading is not a term")

    def test_deflist_dom_and_css_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn('b.type === "deflist"', source)
            self.assertIn('prefix + "deflist"', source)
            self.assertIn('prefix + "defterm"', source)
            self.assertIn('prefix + "defdef"', source)
            self.assertIn('createElement("dl")', source)
            self.assertIn('createElement("dt")', source)
            self.assertIn('createElement("dd")', source)
            self.assertIn("appendRichBlocks(dd, def",
                          source)
        self.assertIn(".chat-rich-deflist", CSS)
        self.assertIn(".chat-rich-defterm", CSS)
        self.assertIn(".chat-rich-defdef", CSS)
        self.assertIn(".richdeflist", CONSOLE)
        self.assertIn(".richdefterm", CONSOLE)
        self.assertIn(".richdefdef", CONSOLE)


if __name__ == "__main__":
    unittest.main()
