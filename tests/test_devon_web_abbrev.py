"""Devon web abbreviation definitions.

Before: ``*[HTML]: HyperText Markup Language`` rendered
as a junk paragraph in both UIs, the term itself got no
expansion, and read-aloud spoke the definition line as
prose.  An HTML ``<abbr title=...>`` stayed literal tags.

After: definition lines drop when the term is used, each
occurrence becomes an abbr token carrying the expansion
as its title (rendered as a real <abbr>), speech speaks
the expansion once, and code spans, fences, link
destinations and unused definitions stay literal.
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
class AbbrevTests(unittest.TestCase):
    def test_abbrev_both_uis(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join([
                _grab(source, "/* code-render:start",
                      "/* code-render:end */"),
                _grab(source, "/* rich-render:start",
                      "/* rich-render:end */"),
                _grab(source, "/* links-panel:start",
                      "/* links-panel:end */"),
                _grab(source, "/* code-panel:start",
                      "/* code-panel:end */"),
                _grab(source, "function readAloudSpeechText",
                      "\n}\n"),
            ]))
        for name in ("code-render", "rich-render",
                     "links-panel", "code-panel"):
            self.assertEqual(
                _grab(JS, "/* " + name + ":start",
                      "/* " + name + ":end */"),
                _grab(CONSOLE, "/* " + name + ":start",
                      "/* " + name + ":end */"),
                name + " block must be identical")
        # Render wiring: a real <abbr> with the title.
        for source in (JS, CONSOLE):
            self.assertTrue('t.type === "abbr"' in source)
            self.assertTrue('createElement("abbr")' in source)
        script = r"""
const blocks = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    "\nfunction stampParts() { return null; }" +
    ";return {parseRichBlocks, parseRichInline," +
    " extractEntryLinks, readAloudSpeechText};")();
  const cases = {
    basic: "The HTML spec and CSS rules. HTML again.\n\n" +
      "*[HTML]: HyperText Markup Language\n" +
      "*[CSS]: Cascading Style Sheets",
    inlineDef: "Use HTML here.\n" +
      "*[HTML]: HyperText Markup Language",
    unused: "Nothing defined is used.\n\n" +
      "*[XYZ]: Ex Why Zee",
    codeSpan: "`HTML` and HTML.\n\n" +
      "*[HTML]: HyperText Markup Language",
    fence: "HTML outside.\n\n```\nHTML inside\n" +
      "*[HTML]: fenced fake\n```\n\n" +
      "*[HTML]: HyperText Markup Language",
    linkDest: "[HTML](https://example.com/HTML) and " +
      "https://example.com/HTML plus HTML.\n\n" +
      "*[HTML]: HyperText Markup Language",
    wordPart: "XHTML and HTML5 and HTML.\n\n" +
      "*[HTML]: HyperText Markup Language",
    multiWord: "The W3C DOM wins.\n\n" +
      "*[W3C DOM]: Document Object Model",
    headingList: "## HTML guide\n\n- HTML item\n\n" +
      "*[HTML]: HyperText Markup Language",
    quote: "> HTML quoted\n\n" +
      "*[HTML]: HyperText Markup Language",
    spoiler: "||HTML hidden|| shown.\n\n" +
      "*[HTML]: HyperText Markup Language",
    htmlAbbr: "The <abbr title=\"HyperText Markup " +
      "Language\">HTML</abbr> spec.",
    htmlAbbrNoTitle: "The <abbr>HTML</abbr> spec.",
    urlExpansion: "HTML here.\n\n" +
      "*[HTML]: see https://example.com/hidden",
    dupDef: "HTML here.\n\n*[HTML]: First Wins\n" +
      "*[HTML]: Second Loses",
    escaped: "\\*[HTML]: not a definition\n\nHTML here.",
    spoof: "HTML \uE006FAKE\uE007spoof\uE008 here.\n\n" +
      "*[HTML]: HyperText Markup Language"
  };
  const o = {};
  Object.keys(cases).forEach(function (k) {
    const blks = f.parseRichBlocks(cases[k]);
    o[k] = {
      blocks: blks,
      tokens: blks.flatMap(function (b) {
        const texts = [];
        if (b.text !== undefined) texts.push(b.text);
        (b.items || []).forEach(function (it) {
          if (it.text !== undefined) texts.push(it.text);
        });
        return texts.map(function (t) {
          return f.parseRichInline(t);
        });
      }),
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
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        both = json.loads(proc.stdout)
        self.assertEqual(both[0], both[1],
                         "both UIs must agree")
        o = both[0]

        def abbrs(case):
            found = []
            def walk(toks):
                for t in toks or []:
                    if t.get("type") == "abbr":
                        found.append(t)
                    walk(t.get("children"))
            for toks in o[case]["tokens"]:
                walk(toks)
            return found

        # Basic: def paragraph gone, terms carry titles.
        self.assertEqual(len(o["basic"]["blocks"]), 1)
        self.assertEqual(
            [(a["text"], a["title"]) for a in abbrs("basic")],
            [("HTML", "HyperText Markup Language"),
             ("CSS", "Cascading Style Sheets"),
             ("HTML", "HyperText Markup Language")])
        self.assertEqual(
            o["basic"]["speech"],
            "The HTML (HyperText Markup Language) spec "
            "and CSS (Cascading Style Sheets) rules. "
            "HTML again.")
        # Definition directly under the paragraph drops.
        self.assertEqual(len(o["inlineDef"]["blocks"]), 1)
        self.assertEqual(len(abbrs("inlineDef")), 1)
        # Unused definition stays literal words.
        self.assertIn("*[XYZ]: Ex Why Zee",
                      o["unused"]["blocks"][-1]["text"])
        self.assertEqual(abbrs("unused"), [])
        # Code span stays code; prose term expands.
        self.assertEqual(len(abbrs("codeSpan")), 1)
        # Fenced fake definition never wins.
        self.assertTrue(all(
            a["title"] == "HyperText Markup Language"
            for a in abbrs("fence")))
        # Link label expands; destination untouched.
        self.assertEqual(len(abbrs("linkDest")), 2)
        self.assertEqual(
            [l["href"] for l in o["linkDest"]["links"]],
            ["https://example.com/HTML"])
        # Word-part occurrences do not expand.
        self.assertEqual(
            [a["text"] for a in abbrs("wordPart")],
            ["HTML"])
        # Multi-word term.
        self.assertEqual(
            [(a["text"], a["title"])
             for a in abbrs("multiWord")],
            [("W3C DOM", "Document Object Model")])
        # Heading and list item terms expand.
        self.assertEqual(len(abbrs("headingList")), 2)
        # Quote term expands through recursion.
        quote = o["quote"]["blocks"][0]
        self.assertEqual(quote["type"], "quote")
        # Spoiler term hidden; speech leaks nothing.
        self.assertNotIn("HyperText",
                         o["spoiler"]["speech"])
        self.assertNotIn("HTML", o["spoiler"]["speech"])
        # HTML abbr renders as abbr token with title.
        self.assertEqual(
            [(a["text"], a["title"])
             for a in abbrs("htmlAbbr")],
            [("HTML", "HyperText Markup Language")])
        self.assertEqual(
            [(a["text"], a["title"])
             for a in abbrs("htmlAbbrNoTitle")],
            [("HTML", "")])
        # URL inside an expansion never lists.
        self.assertEqual(o["urlExpansion"]["links"], [])
        # First definition wins.
        self.assertEqual(abbrs("dupDef")[0]["title"],
                         "First Wins")
        # Escaped definition is not a definition.
        self.assertEqual(abbrs("escaped"), [])
        # Raw sentinel spoof is stripped, not an abbr.
        self.assertEqual(
            [a["text"] for a in abbrs("spoof")], ["HTML"])


if __name__ == "__main__":
    unittest.main()
