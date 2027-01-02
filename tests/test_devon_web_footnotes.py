"""Devon web markdown footnotes.

Before: a reply citing sources with footnotes -- "fact[^1]"
plus a "[^1]: source note" definition line, the shape models
commonly emit for sourced answers -- rendered as literal
brackets in both UIs and the definition showed as a raw
paragraph, so the note was never tied to the claim.

After: defined footnote references become numbered
superscript markers (numbered by first reference, repeats
share a number), used definitions collect into a footnotes
block at the end of the reply with their links intact, and
the marker jumps to its note. Undefined references, escaped
and code-span copies stay literal; an unused definition
stays visible words.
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
class FootnoteTests(unittest.TestCase):
    def _extract(self, source, name):
        match = re.search(
            r"/\* " + name + r":start.*?"
            r"/\* " + name + r":end \*/", source, re.S)
        self.assertIsNotNone(match, name)
        return match.group(0)

    def test_footnotes_both_uis(self):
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
  const render = function (s) {
    const blocks = f.parseRichBlocks(s);
    const toks = [];
    blocks.forEach(function (b) {
      const texts = b.type === "list"
        ? b.items.map(function (it) { return it.text; })
        : b.type === "footnotes"
          ? b.items.map(function (it) { return it.text; })
          : [b.text || ""];
      texts.forEach(function (t) {
        f.parseRichInline(t).forEach(function (tok) {
          toks.push({type: tok.type, num: tok.num || 0,
            href: tok.href || "", text: tok.text || "",
            kids: (tok.children || []).map(function (c) {
              return c.text || ""; }).join("")});
        });
      });
    });
    return {blocks: blocks.map(function (b) {
      return {type: b.type, text: b.text || "",
        items: (b.items || []).map(function (it) {
          return {num: it.num || 0, text: it.text || ""};
        })}; }),
      toks: toks};
  };
  return {
    basic: render("fact[^1] and more[^note] done\\n\\n" +
      "[^1]: first https://example.com/a\\n" +
      "[^note]: second *note*"),
    order: render("bee[^b] aye[^a]\\n\\n" +
      "[^a]: alpha\\n[^b]: beta"),
    repeat: render("one[^x] two[^x]\\n\\n[^x]: shared"),
    undef: render("fact[^missing] here"),
    unused: render("hello\\n\\n[^1]: orphan note"),
    code: render("`[^1]`\\n\\n[^1]: source note"),
    escaped: render("\\\\[^1] literal\\n\\n[^1]: source note"),
    cont: render("fact[^1]\\n\\n[^1]: first line\\n" +
      "    continued here")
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
            def notes(key):
                return [b for b in got[key]["blocks"]
                        if b["type"] == "footnotes"]

            def refs(key):
                return [t["num"] for t in got[key]["toks"]
                        if t["type"] == "footnote"]

            def words(key):
                return "".join(
                    t["text"] for t in got[key]["toks"]
                    if t["type"] == "text")

            # Basic: numbered refs, notes collected at the
            # end in reference order, definition lines gone
            # from the body, links inside notes intact.
            self.assertEqual(refs("basic"), [1, 2])
            self.assertNotIn("[^", words("basic"))
            self.assertEqual(len(notes("basic")), 1)
            self.assertEqual(
                [(it["num"], it["text"])
                 for it in notes("basic")[0]["items"]],
                [(1, "first https://example.com/a"),
                 (2, "second *note*")])
            self.assertEqual(
                got["basic"]["blocks"][-1]["type"], "footnotes")
            self.assertIn(
                "https://example.com/a",
                [t["href"] for t in got["basic"]["toks"]
                 if t["type"] == "link"])
            # Numbering follows first reference, not the
            # definition order.
            self.assertEqual(refs("order"), [1, 2])
            self.assertEqual(
                [(it["num"], it["text"])
                 for it in notes("order")[0]["items"]],
                [(1, "beta"), (2, "alpha")])
            # A repeated reference shares its number and
            # its single note.
            self.assertEqual(refs("repeat"), [1, 1])
            self.assertEqual(
                len(notes("repeat")[0]["items"]), 1)
            # Undefined, code-span and escaped copies stay
            # literal; no footnotes block is invented.
            self.assertEqual(refs("undef"), [])
            self.assertEqual(notes("undef"), [])
            self.assertIn("[^missing]", words("undef"))
            self.assertEqual(refs("code"), [])
            self.assertEqual(notes("code"), [])
            self.assertIn(
                "[^1]",
                "".join(t["text"] for t in got["code"]["toks"]
                        if t["type"] == "code"))
            self.assertEqual(refs("escaped"), [])
            self.assertEqual(notes("escaped"), [])
            self.assertIn("[^1]", words("escaped"))
            # An unused definition stays visible words.
            self.assertEqual(notes("unused"), [])
            self.assertIn(
                "[^1]: orphan note",
                [b["text"] for b in got["unused"]["blocks"]])
            # An indented continuation joins its note.
            self.assertEqual(refs("cont"), [1])
            self.assertEqual(
                notes("cont")[0]["items"][0]["text"],
                "first line continued here")

    def test_footnote_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn("function extractRichFootnotes",
                          source)
            self.assertIn('t.type === "footnote"', source)
            self.assertIn('b.type === "footnotes"', source)
            self.assertIn('prefix + "footnote-ref"', source)
            self.assertIn('prefix + "footnotes"', source)
        self.assertIn(".chat-rich-footnote-ref", CSS)
        self.assertIn(".chat-rich-footnotes", CSS)
        self.assertIn(".richfootnote-ref", CONSOLE)
        self.assertIn(".richfootnotes", CONSOLE)


if __name__ == "__main__":
    unittest.main()
