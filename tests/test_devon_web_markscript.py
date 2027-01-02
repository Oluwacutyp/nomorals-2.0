"""Devon web highlight / superscript / subscript marks.

Before: ``==marked text==``, ``H~2~O`` and ``x^2^``
rendered as literal marker soup in both UIs and
read-aloud spoke the markers, even though the HTML
equivalents (``<mark>``, ``<sub>``, ``<sup>``) already
rendered through mark/sub/sup tokens with CSS in
both UIs.

After: the extended-markdown trio renders through
the same tokens -- ``==...==`` highlight, ``~...~``
subscript, ``^...^`` superscript (no spaces inside
the script forms, so ``x^2 + y^2`` and ``~/notes``
stay literal) -- and speech speaks the words without
the markers. Comparisons (``a == b``), ``===``,
unclosed and empty forms, code spans and escapes
stay literal; ``~~strike~~`` still wins over
subscript. Raw text is unmutated.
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
class MarkScriptTests(unittest.TestCase):
    def test_mark_sup_sub_both_uis(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join([
                _grab(source, "/* rich-render:start",
                      "/* rich-render:end */"),
                _grab(source, "/* links-panel:start",
                      "/* links-panel:end */"),
                _grab(source, "function readAloudSpeechText",
                      "\n}\n"),
            ]))
        for name in ("rich-render", "links-panel"):
            self.assertEqual(
                _grab(JS, "/* " + name + ":start",
                      "/* " + name + ":end */"),
                _grab(CONSOLE, "/* " + name + ":start",
                      "/* " + name + ":end */"),
                name + " block must be identical")
        self.assertEqual(
            _grab(JS, "function readAloudSpeechText", "\n}\n"),
            _grab(CONSOLE, "function readAloudSpeechText",
                  "\n}\n"),
            "speech function must be identical")
        script = r"""
const blocks = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    ";return {parseRichInline, parseRichBlocks," +
    " extractEntryLinks, readAloudSpeechText};")();
  const cases = {
    mark: "a ==marked text== b",
    sub: "H~2~O and CO~2~ done",
    sup: "x^2^ and E=mc^2^ done",
    nested: "==a **bold** b== and **==both==** end",
    inLink: "[==marked== x^2^](https://example.com/x)",
    inSpoiler: "||==secret mark== H~2~O|| end",
    table: "| A |\n|---|\n| ==cell== H~2~O |",
    compare: "a == b and x === y",
    unclosed: "==unclosed and x^2 and H~2O",
    empty: "==== and ^^ and ~~",
    codeSpan: "`==code== H~2~O` done",
    escaped: "\\==not mark== and x\\^2^ done",
    strike: "~~gone~~ and H~2~O",
    tildePath: "see ~/notes and a ~ b done",
    caretMath: "x^2 + y^2 done",
    approx: "about ~5 kg or ~10 kg",
  };
  const o = {};
  for (const [k, v] of Object.entries(cases)) {
    o[k] = {inline: f.parseRichInline(v),
      blocks: f.parseRichBlocks(v),
      links: f.extractEntryLinks(v),
      speech: f.readAloudSpeechText(v)};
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
        d = both[0]

        def types(case):
            return [t["type"] for t in d[case]["inline"]]

        def text_of(tok):
            if tok["type"] == "text":
                return tok["text"]
            return "".join(text_of(c)
                           for c in tok.get("children", []))

        # Highlight renders as a mark token.
        self.assertEqual(types("mark"),
                         ["text", "mark", "text"])
        self.assertEqual(text_of(d["mark"]["inline"][1]),
                         "marked text")
        self.assertEqual(d["mark"]["speech"],
                         "a marked text b")
        # Subscript / superscript tokens, words intact.
        self.assertIn("sub", types("sub"))
        self.assertEqual(
            [text_of(t) for t in d["sub"]["inline"]
             if t["type"] == "sub"], ["2", "2"])
        self.assertEqual(d["sub"]["speech"],
                         "H2O and CO2 done")
        self.assertIn("sup", types("sup"))
        self.assertEqual(
            [text_of(t) for t in d["sup"]["inline"]
             if t["type"] == "sup"], ["2", "2"])
        self.assertEqual(d["sup"]["speech"],
                         "x2 and E=mc2 done")
        # Nesting both ways.
        self.assertEqual(types("nested")[0], "mark")
        self.assertEqual(
            d["nested"]["inline"][0]["children"][1]["type"],
            "strong")
        strong = [t for t in d["nested"]["inline"]
                  if t["type"] == "strong"][0]
        self.assertEqual(strong["children"][0]["type"],
                         "mark")
        self.assertEqual(d["nested"]["speech"],
                         "a bold b and both end")
        # Inside a link label and a spoiler.
        link = d["inLink"]["inline"][0]
        self.assertEqual(link["type"], "link")
        self.assertEqual(
            [t["type"] for t in link["children"]
             if t["type"] != "text"], ["mark", "sup"])
        self.assertEqual(d["inLink"]["speech"],
                         "marked x2")
        spoiler = d["inSpoiler"]["inline"][0]
        self.assertEqual(spoiler["type"], "spoiler")
        self.assertEqual(
            [t["type"] for t in spoiler["children"]
             if t["type"] != "text"], ["mark", "sub"])
        self.assertEqual(d["inSpoiler"]["speech"],
                         "Spoiler hidden. end")
        # Table cell keeps the marks as cell text the
        # inline renderer then marks up.
        cell = d["table"]["blocks"][0]["rows"][0][0]
        self.assertEqual(cell, "==cell== H~2~O")
        self.assertEqual(d["table"]["speech"],
                         ", A, cell H2O,")
        # Literal forms stay literal.
        for case in ("compare", "unclosed", "tildePath",
                     "caretMath", "approx"):
            self.assertNotIn("mark", types(case), case)
            self.assertNotIn("sub", types(case), case)
            self.assertNotIn("sup", types(case), case)
        self.assertEqual(d["compare"]["speech"],
                         "a == b and x === y")
        self.assertEqual(types("codeSpan")[0], "code")
        self.assertEqual(
            d["codeSpan"]["inline"][0]["text"],
            "==code== H~2~O")
        self.assertNotIn("mark", types("escaped"))
        self.assertNotIn("sup", types("escaped"))
        # Strike still wins over subscript.
        self.assertEqual(types("strike")[0], "del")
        self.assertIn("sub", types("strike"))
        self.assertEqual(d["strike"]["speech"],
                         "gone and H2O")
        # Empty forms never become empty tokens.
        for case in ("empty",):
            for tok in d[case]["inline"]:
                if tok["type"] in ("mark", "sub", "sup"):
                    self.assertTrue(text_of(tok), case)


if __name__ == "__main__":
    unittest.main()
