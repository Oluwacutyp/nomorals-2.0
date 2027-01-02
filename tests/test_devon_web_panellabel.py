"""Devon web links-panel labels list visible words.

Before: the panel carried raw markdown machinery in
labels while the message rendered (and read-aloud
spoke) the visible words: ``[$x^2$ docs](...)``
listed as "$x^2$ docs", ``[docs[^1]](...)`` as
"docs[^1]", ``[:smile: party](...)`` as
":smile: party", and strike/highlight/emphasis/HTML
labels listed their markers and tags.  Searching the
panel for what the reader saw missed.

After: panel labels list the visible words -- maths
as its rendered text, a defined footnote marker
dropped, emoji shortcodes expanded, emphasis/marks
and safe inline HTML stripped to their words -- in
both UIs.  Code-span and escaped forms stay literal,
currency/unknown/clock forms stay literal, an
undefined footnote marker stays, and spoiler-hidden
label words never list.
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
class PanelLabelTests(unittest.TestCase):
    def test_panel_label_visible_words_both_uis(self):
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
        for name in ("/* links-panel:start",
                     "/* rich-render:start"):
            end = name.replace(":start", ":end */")
            self.assertEqual(_grab(JS, name, end),
                             _grab(CONSOLE, name, end),
                             name + " must be identical")
        script = r"""
const blocks = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    "\nfunction stampParts() { return null; }" +
    ";return {extractEntryLinks," +
    " readAloudSpeechText};")();
  const cases = {
    maths: "[$x^2$ docs](https://example.com) end",
    mathsDisplay:
      "[$$x^2$$ docs](https://example.com) end",
    mathsParen:
      "[\\(x^2\\) docs](https://example.com) end",
    mathsRef: "[$x^2$ docs][d] end\n\n" +
      "[d]: https://example.com",
    mathsAlt: "![$x^2$ chart]" +
      "(https://example.com/i.png) end",
    mathsTitle: "[](https://example.com " +
      "\"$x^2$ title\") end",
    foot: "[docs[^1]](https://example.com) end\n\n" +
      "[^1]: note text",
    footAlt: "![chart[^1]]" +
      "(https://example.com/i.png) end\n\n[^1]: note",
    footNoDef: "[docs[^1]](https://example.com) end",
    short: "[:smile: party](https://example.com) end",
    flag: "[:flag_ng: Lagos](https://example.com) end",
    skin: "[:wave::skin-tone-3: hi]" +
      "(https://example.com) end",
    shortAlt: "![:smile: face]" +
      "(https://example.com/i.png) end",
    strike: "[~~old~~ new](https://example.com) end",
    highlight:
      "[==marked== words](https://example.com) end",
    subSup: "[H~2~O x^2^](https://example.com) end",
    emph: "[**bold** *ital* _under_]" +
      "(https://example.com) end",
    html: "[<b>bold</b> <em>words</em>]" +
      "(https://example.com) end",
    htmlBr: "[line<br>break](https://example.com) end",
    htmlAbbr: "[<abbr title=\"HyperText\">HTML</abbr>" +
      " guide](https://example.com) end",
    htmlCode: "[<code>**bold**</code> literal]" +
      "(https://example.com) end",
    htmlUnknown:
      "[<widget>thing</widget> words]" +
      "(https://example.com) end",
    codeMaths: "[`$x^2$` literal]" +
      "(https://example.com) end",
    codeShort: "[`:smile:` literal]" +
      "(https://example.com) end",
    codeEmph: "[`**bold**` literal]" +
      "(https://example.com) end",
    escapedEmph:
      "[\\*not emph\\* words](https://example.com) end",
    escapedShort:
      "[\\:smile: literal](https://example.com) end",
    currency:
      "[cost $5 and $10 total](https://example.com) end",
    mathsUnclosed: "[$x^2 docs](https://example.com) end",
    shortUnknown: "[:nope: party](https://example.com) end",
    clock: "[meet 12:30:45 now](https://example.com) end",
    snake: "[snake_case_name guide]" +
      "(https://example.com) end",
    spoiler: "[see ||hidden words|| guide]" +
      "(https://example.com) end",
    entity: "[Fish &amp; Chips](https://example.com) end",
    discord: "[<@123456> profile]" +
      "(https://example.com) end"
  };
  const o = {};
  for (const k of Object.keys(cases)) {
    o[k] = {
      links: f.extractEntryLinks(cases[k]),
      speech: f.readAloudSpeechText(cases[k])
    };
  }
  return o;
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        both = json.loads(proc.stdout)
        self.assertEqual(both[0], both[1],
                         "both UIs must agree")
        o = both[0]

        def label(key):
            links = o[key]["links"]
            self.assertEqual(len(links), 1, key)
            return links[0]["label"]

        self.assertEqual(label("maths"), "x2 docs")
        self.assertEqual(label("mathsDisplay"), "x2 docs")
        self.assertEqual(label("mathsParen"), "x2 docs")
        self.assertEqual(label("mathsRef"), "x2 docs")
        self.assertEqual(label("mathsAlt"), "x2 chart")
        self.assertEqual(label("mathsTitle"), "x2 title")
        self.assertEqual(label("foot"), "docs")
        self.assertEqual(label("footAlt"), "chart")
        self.assertEqual(label("footNoDef"), "docs[^1]")
        self.assertEqual(label("short"), "\U0001F604 party")
        self.assertEqual(
            label("flag"),
            "\U0001F1F3\U0001F1EC Lagos")
        self.assertIn("hi", label("skin"))
        self.assertNotIn(":wave:", label("skin"))
        self.assertNotIn("skin-tone", label("skin"))
        self.assertEqual(label("shortAlt"),
                         "\U0001F604 face")
        self.assertEqual(label("strike"), "old new")
        self.assertEqual(label("highlight"),
                         "marked words")
        self.assertEqual(label("subSup"), "H2O x2")
        self.assertEqual(label("emph"),
                         "bold ital under")
        self.assertEqual(label("html"), "bold words")
        self.assertEqual(label("htmlBr"), "line break")
        self.assertEqual(label("htmlAbbr"), "HTML guide")
        self.assertEqual(label("htmlCode"),
                         "**bold** literal")
        self.assertEqual(label("htmlUnknown"),
                         "<widget>thing</widget> words")
        # Literal forms stay literal.
        self.assertEqual(label("codeMaths"),
                         "$x^2$ literal")
        self.assertEqual(label("codeShort"),
                         ":smile: literal")
        self.assertEqual(label("codeEmph"),
                         "**bold** literal")
        self.assertEqual(label("escapedEmph"),
                         "*not emph* words")
        self.assertEqual(label("escapedShort"),
                         ":smile: literal")
        self.assertEqual(label("currency"),
                         "cost $5 and $10 total")
        self.assertEqual(label("mathsUnclosed"),
                         "$x^2 docs")
        self.assertEqual(label("shortUnknown"),
                         ":nope: party")
        self.assertEqual(label("clock"),
                         "meet 12:30:45 now")
        self.assertEqual(label("snake"),
                         "snake_case_name guide")
        self.assertEqual(label("entity"),
                         "Fish & Chips")
        self.assertEqual(label("discord"),
                         "@user profile")
        # Spoiler-hidden words never list.
        self.assertEqual(label("spoiler"), "see guide")
        self.assertNotIn("hidden", label("spoiler"))


if __name__ == "__main__":
    unittest.main()
