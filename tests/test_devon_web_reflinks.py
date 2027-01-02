"""Devon web reference-style markdown links.

Before: a reply citing sources the way models commonly do --
"see [the docs][1]" with a "[1]: https://..." definition line
at the end (or collapsed "[docs][]" / shortcut "[docs]") --
rendered as literal brackets in both UIs, the definition line
showed as a raw paragraph, and the links panel listed the raw
URL instead of the chosen label.

After: full, collapsed and shortcut reference links (and
reference images) resolve through their definitions, used
definition lines leave the rendered reply, and the links panel
lists the chosen label. Undefined references, javascript:/
credential definitions and code-span copies stay
literal; an unused definition stays visible words.
(Footnotes resolve since audit130.)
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


@unittest.skipUnless(shutil.which("node"), "node required")
class RefLinkTests(unittest.TestCase):
    def _extract(self, source, name):
        match = re.search(
            r"/\* " + name + r":start.*?"
            r"/\* " + name + r":end \*/", source, re.S)
        self.assertIsNotNone(match, name)
        return match.group(0)

    def test_reference_links_both_uis(self):
        rich = [self._extract(JS, "rich-render"),
                self._extract(CONSOLE, "rich-render")]
        self.assertEqual(rich[0], rich[1],
                         "rich-render block must be identical")
        panel = [self._extract(JS, "links-panel"),
                 self._extract(CONSOLE, "links-panel")]
        self.assertEqual(panel[0], panel[1],
                         "links-panel block must be identical")
        script = """
const payload = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const rich = payload[0];
const panel = payload[1];
const out = rich.map(function (block, idx) {
  const f = new Function(block +
    ";return {parseRichInline, parseRichBlocks};")();
  const g = new Function(block + panel[idx] +
    ";return {extractEntryLinks};")();
  const render = function (s) {
    const blocks = f.parseRichBlocks(s);
    const toks = [];
    blocks.forEach(function (b) {
      const texts = b.type === "list"
        ? b.items.map(function (it) { return it.text; })
        : [b.text || ""];
      texts.forEach(function (t) {
        f.parseRichInline(t).forEach(function (tok) {
          toks.push({type: tok.type, href: tok.href || "",
            title: tok.title || "", text: tok.text || "",
            alt: tok.alt || "",
            kids: (tok.children || []).map(function (c) {
              return c.text || ""; }).join("")});
        });
      });
    });
    return {blocks: blocks.map(function (b) {
      return {type: b.type, text: b.text || ""}; }),
      toks: toks};
  };
  return {
    full: render("see [the docs][1] please\\n\\n" +
      "[1]: https://example.com/docs"),
    collapsed: render("[docs][] here\\n\\n" +
      "[docs]: https://example.com/d"),
    shortcut: render("read [Docs] now\\n\\n" +
      "[docs]: https://example.com/d"),
    titled: render("[docs][d]\\n\\n" +
      '[d]: <https://example.com/d> "The Docs"'),
    image: render("![kite][k]\\n\\n" +
      "[k]: https://cdn.example.com/kite.png"),
    undef: render("see [missing][9] here"),
    js: render("[x][j]\\n\\n[j]: javascript:alert(1)"),
    cred: render("[x][c]\\n\\n" +
      "[c]: https://user:pass@example.com/d"),
    code: render("`[docs][1]`\\n\\n" +
      "[1]: https://example.com/docs"),
    footnote: render("fact[^1]\\n\\n[^1]: source note"),
    unused: render("hello\\n\\n[1]: https://example.com/docs"),
    panel: g.extractEntryLinks(
      "see [the docs][1]\\n\\n[1]: https://example.com/docs")
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps([rich, panel]),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for got in json.loads(proc.stdout):
            def links(key):
                return [t for t in got[key]["toks"]
                        if t["type"] == "link"]

            def words(key):
                return "".join(
                    t["text"] for t in got[key]["toks"]
                    if t["type"] == "text")

            self.assertEqual(links("full"), [{
                "type": "link",
                "href": "https://example.com/docs",
                "title": "", "text": "", "alt": "",
                "kids": "the docs"}])
            self.assertEqual(words("full"), "see  please")
            self.assertEqual(
                [b["text"] for b in got["full"]["blocks"]],
                ["see [the docs](https://example.com/docs)"
                 " please"])
            self.assertEqual(
                links("collapsed")[0]["href"],
                "https://example.com/d")
            self.assertEqual(
                links("collapsed")[0]["kids"], "docs")
            self.assertEqual(
                links("shortcut")[0]["href"],
                "https://example.com/d")
            self.assertEqual(
                links("shortcut")[0]["kids"], "Docs")
            self.assertEqual(
                links("titled")[0]["href"],
                "https://example.com/d")
            self.assertEqual(
                links("titled")[0]["title"], "The Docs")
            imgs = [t for t in got["image"]["toks"]
                    if t["type"] == "image"]
            self.assertEqual(
                [(t["href"], t["alt"]) for t in imgs],
                [("https://cdn.example.com/kite.png", "kite")])
            for key in ("undef", "js", "cred", "footnote"):
                self.assertEqual(links(key), [], key)
            # Code-span copy stays literal; the then-unused
            # definition stays visible (its raw URL autolinks
            # as before, never under the code label).
            self.assertEqual(
                [t["kids"] for t in links("code")],
                ["https://example.com/docs"])
            self.assertIn(
                "[docs][1]",
                "".join(t["text"] for t in got["code"]["toks"]
                        if t["type"] == "code"))
            self.assertIn("[missing][9]", words("undef"))
            # Footnotes resolve since audit130: no literal
            # marker, a footnotes block carries the note.
            self.assertNotIn("[^1]", words("footnote"))
            self.assertIn(
                "footnotes",
                [b["type"]
                 for b in got["footnote"]["blocks"]])
            # Unused definition stays visible words.
            self.assertIn(
                "[1]: https://example.com/docs",
                [b["text"] for b in got["unused"]["blocks"]])
            self.assertEqual(got["panel"], [{
                "href": "https://example.com/docs",
                "label": "the docs"}])

    def test_resolver_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn("function resolveRichRefs", source)
            self.assertIn("richBlockHtml(text)", source)
            self.assertIn("s = resolveRichRefs(s)", source)


if __name__ == "__main__":
    unittest.main()
