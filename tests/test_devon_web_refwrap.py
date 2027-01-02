"""Devon web wrapped reference definitions.

Before: a reference definition wrapped the way docs
and models wrap long destinations -- the title on the
next line (``[d]: https://...`` then ``  "The Docs"``)
or the destination itself on the next line
(``[d]:`` then ``  https://...``) -- left the title as
a stray quoted paragraph in both UIs, read-aloud spoke
it as prose, the tooltip was lost, and a wrapped
destination never resolved at all, so ``[docs][d]``
stayed literal soup while the links panel listed the
bare URL under itself.

After: both wrapped forms resolve like the one-line
form in render, panel and speech; a title line only
binds immediately after its definition (a blank line
or an existing same-line title leaves the quoted line
as real words), an unused definition stays literal
whole, and unsafe destinations still link nothing.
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
class RefWrapTests(unittest.TestCase):
    def test_wrapped_ref_defs_both_uis(self):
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
        self.assertEqual(
            _grab(JS, "function readAloudSpeechText",
                  "\n}\n"),
            _grab(CONSOLE, "function readAloudSpeechText",
                  "\n}\n"),
            "read-aloud must be identical")
        script = r"""
const blocks = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    "\nfunction stampParts() { return null; }" +
    ";return {parseRichBlocks, parseRichInline," +
    " extractEntryLinks, readAloudSpeechText};")();
  const cases = {
    titleNext: "See [docs][d] here\n\n" +
      '[d]: https://example.com/docs\n  "The Docs"',
    titleSq: "See [docs][d] here\n\n" +
      "[d]: https://example.com/docs\n  'The Docs'",
    titleParen: "See [docs][d] here\n\n" +
      "[d]: https://example.com/docs\n  (The Docs)",
    destNext: "See [docs][d] here\n\n[d]:\n" +
      '  https://example.com/docs "The Docs"',
    destTitleNext: "See [docs][d] here\n\n[d]:\n" +
      "  https://example.com/docs\n  'The Docs'",
    imgTitleNext: "![alt][i]\n\n" +
      '[i]: https://example.com/i.png\n  "Img Title"',
    emptyTitleNext: "See [][d] here\n\n" +
      '[d]: https://example.com/docs\n  "The Docs"',
    anchorTitleNext: "Jump [install][j] now\n\n" +
      '## Install\n\n[j]: #install\n  "Install section"',
    unused: "No link here\n\n" +
      '[d]: https://example.com\n  "Unused Title"',
    blankLine: "See [docs][d]\n\n" +
      '[d]: https://example.com\n\n  "Not A Title"',
    quotedAfter: "See [docs][d]\n\n" +
      '[d]: https://example.com "Real Title"\n' +
      '  "Quoted words"',
    unsafeDest: "See [docs][d] here\n\n[d]:\n" +
      "  javascript:alert",
    spoilerTitle: "See [docs][d] here\n\n" +
      "[d]: https://example.com\n" +
      '  "||secret words||"',
    longTitle: "See [docs][d] here\n\n" +
      "[d]: https://example.com\n  \"" +
      "x".repeat(250) + "\"",
    codeRef: "Code `[docs][d]` stays\n\n" +
      '[d]: https://example.com\n  "The Docs"'
  };
  const o = {};
  Object.keys(cases).forEach(function (k) {
    const blks = f.parseRichBlocks(cases[k]);
    o[k] = {
      blocks: blks,
      tokens: blks.flatMap(function (b) {
        return b.text !== undefined
          ? [f.parseRichInline(b.text)] : [];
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

        def toks(key):
            return [t for group in o[key]["tokens"]
                    for t in group]

        def links(key):
            return [t for t in toks(key)
                    if t["type"] in ("link", "anchor",
                                     "image")]

        def kid_text(tok):
            return "".join(c.get("text", "")
                           for c in tok.get("children", []))

        # Title on the next line, all three quote
        # forms: one block, titled link, no stray
        # paragraph, title never spoken as prose.
        for key in ("titleNext", "titleSq",
                    "titleParen", "destNext",
                    "destTitleNext"):
            self.assertEqual(len(o[key]["blocks"]), 1,
                             (key, o[key]["blocks"]))
            got = links(key)
            self.assertEqual(len(got), 1, (key, o[key]))
            self.assertEqual(got[0]["href"],
                             "https://example.com/docs")
            self.assertEqual(kid_text(got[0]), "docs")
            self.assertEqual(got[0].get("title"),
                             "The Docs", key)
            self.assertEqual(o[key]["links"], [{
                "href": "https://example.com/docs",
                "label": "docs"}], key)
            self.assertEqual(o[key]["speech"],
                             "See docs here.", key)

        # Image reference: title rides, no stray line.
        self.assertEqual(len(o["imgTitleNext"]["blocks"]),
                         1)
        got = links("imgTitleNext")
        self.assertEqual(len(got), 1, o["imgTitleNext"])
        self.assertEqual(got[0]["type"], "image")
        self.assertNotIn("Img Title",
                         o["imgTitleNext"]["speech"])

        # Empty label takes the wrapped title as its
        # visible words, panel label and speech.
        got = links("emptyTitleNext")
        self.assertEqual(len(got), 1,
                         o["emptyTitleNext"])
        self.assertEqual(kid_text(got[0]), "The Docs")
        self.assertEqual(o["emptyTitleNext"]["links"], [{
            "href": "https://example.com/docs",
            "label": "The Docs"}])
        self.assertEqual(o["emptyTitleNext"]["speech"],
                         "See The Docs here.")

        # Heading-jump reference with wrapped title.
        got = links("anchorTitleNext")
        self.assertEqual(len(got), 1,
                         o["anchorTitleNext"])
        self.assertEqual(got[0]["type"], "anchor")
        self.assertEqual(got[0]["target"], "install")
        self.assertNotIn("Install section",
                         o["anchorTitleNext"]["speech"])

        # Unused definition stays literal whole,
        # title line included.
        self.assertIn("Unused Title",
                      json.dumps(o["unused"]["blocks"]))
        self.assertIn("[d]:",
                      json.dumps(o["unused"]["blocks"]))

        # A blank line breaks the binding: the quoted
        # line is real words again.
        self.assertIn("Not A Title",
                      json.dumps(o["blankLine"]["blocks"]))
        self.assertIn("Not A Title",
                      o["blankLine"]["speech"])

        # A same-line title already bound: the next
        # quoted line is real words, not a second
        # title.
        got = links("quotedAfter")
        self.assertEqual(got[0].get("title"),
                         "Real Title")
        self.assertIn("Quoted words",
                      json.dumps(
                          o["quotedAfter"]["blocks"]))

        # Wrapped unsafe destination links nothing.
        self.assertEqual(links("unsafeDest"), [])
        self.assertEqual(o["unsafeDest"]["links"], [])

        # A spoiler-hidden wrapped title never leaks
        # into render, panel or speech.
        self.assertNotIn(
            "secret",
            json.dumps(o["spoilerTitle"]["tokens"]) +
            json.dumps(o["spoilerTitle"]["links"]) +
            o["spoilerTitle"]["speech"])
        got = links("spoilerTitle")
        self.assertEqual(len(got), 1, o["spoilerTitle"])
        self.assertEqual(got[0].get("title"), "Spoiler")

        # Wrapped titles are bounded like same-line
        # ones.
        got = links("longTitle")
        self.assertLessEqual(
            len(got[0].get("title", "")), 200)
        self.assertEqual(len(o["longTitle"]["blocks"]),
                         1)

        # A reference inside a code span stays exact
        # and its definition stays literal.
        self.assertNotIn(
            "docs",
            [kid_text(t) for t in links("codeRef")])
        self.assertIn("[docs][d]",
                      json.dumps(o["codeRef"]["tokens"]))
        self.assertIn("The Docs",
                      json.dumps(o["codeRef"]["blocks"]))


if __name__ == "__main__":
    unittest.main()
