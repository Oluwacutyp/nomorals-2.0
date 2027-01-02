"""Devon web reference label/id separator forms.

Before: audit176 let a reference label or id wrap over
a soft line break, but the break (or a single space)
between the label bracket and the id bracket broke the
construct: "[docs]\\n[d]" rendered literal "[docs]"
plus a shortcut link labelled "d", the links panel
listed it under "d" and read-aloud spoke "[docs]. d".
Images, linked images (either half), collapsed and
empty-label forms, quote and list continuations souped
the same way, and a code span wrapping the form was
rewritten inside the code.

After: one space or one soft line break (quote markers
and list indent included) may separate label and id in
render, the links panel and read-aloud alike; a blank
line, a heading, separate list items, code spans and
escaped forms never fuse, an undefined id leaves the
shortcut reading, and a spoiler-hidden form leaks
nothing.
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
class RefSepTests(unittest.TestCase):
    def test_separated_reference_forms_both_uis(self):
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
    ";return {parseRichBlocks, parseRichInline," +
    " extractEntryLinks, readAloudSpeechText};")();
  const cases = {
    wrap: "[docs]\n[d] here\n\n[d]: https://example.com",
    space: "[docs] [d] here\n\n[d]: https://example.com",
    imgWrap: "![alt]\n[i] here\n\n" +
      "[i]: https://example.com/i.png",
    linkedOuter: "[![alt][i]]\n[d] here\n\n" +
      "[i]: https://example.com/i.png\n" +
      "[d]: https://example.com",
    linkedInner: "[![alt]\n[i]][d] here\n\n" +
      "[i]: https://example.com/i.png\n" +
      "[d]: https://example.com",
    linkedSpace: "[![alt][i]] [d] here\n\n" +
      "[i]: https://example.com/i.png\n" +
      "[d]: https://example.com",
    collapsed: "[docs]\n[] here\n\n" +
      "[docs]: https://example.com",
    empty: "[]\n[d] here\n\n" +
      "[d]: https://example.com \"Docs title\"",
    quote: "> [docs]\n> [d] here\n>\n" +
      "> [d]: https://example.com",
    nestedQuote: "> > [docs]\n> > [d] here\n> >\n" +
      "> > [d]: https://example.com",
    listWrap: "- [docs]\n  [d] here\n\n" +
      "[d]: https://example.com",
    spoiler: "||[docs]\n[d] secret|| end\n\n" +
      "[d]: https://example.com",
    code: "`[docs]\n[d]` here\n\n" +
      "[d]: https://example.com",
    escaped: "\\[docs]\n[d] here\n\n" +
      "[d]: https://example.com",
    blank: "[docs]\n\n[d] here\n\n" +
      "[d]: https://example.com",
    heading: "## [docs]\n[d] title\n\n" +
      "[d]: https://example.com",
    listItems: "- [docs]\n- [d] here\n\n" +
      "[d]: https://example.com\n" +
      "[docs]: https://example.com/docs",
    undefId: "[docs]\n[other] here\n\n" +
      "[docs]: https://example.com/docs",
    priority: "[docs]\n[d] here\n\n" +
      "[d]: https://example.com\n" +
      "[docs]: https://example.com/docs",
    anchor: "[Install]\n[i] here\n\n[i]: #install\n\n" +
      "## Install",
    unsafe: "[docs]\n[d] here\n\n" +
      "[d]: javascript:alert(1)",
    cred: "[docs]\n[d] here\n\n" +
      "[d]: https://user:pass@example.com",
    footnoteAfter: "[docs]\n[^1] here\n\n" +
      "[docs]: https://example.com\n[^1]: note words",
    task: "- [ ] task\n[d] here\n\n" +
      "[d]: https://example.com",
    tableSpace: "| A |\n|---|\n| [docs] [d] |\n\n" +
      "[d]: https://example.com",
    continuity: "[a]\n[b] and\nmore words\n\n" +
      "[b]: https://example.com/b",
    twoRefs: "[a]\n[b] and [c]\n[d] here\n\n" +
      "[b]: https://example.com/b\n" +
      "[d]: https://example.com/d"
  };
  const o = {};
  Object.keys(cases).forEach(function (k) {
    const t = cases[k];
    const bs = f.parseRichBlocks(t);
    const texts = [];
    bs.forEach(function (b) {
      if (b.type === "list") {
        b.items.forEach(function (it) {
          texts.push(it.text); });
      } else if (b.type === "table") {
        (b.header || []).forEach(function (c) {
          texts.push(c); });
        (b.rows || []).forEach(function (row) {
          row.forEach(function (c) { texts.push(c); });
        });
      } else if (b.type === "footnotes") {
        b.items.forEach(function (it) {
          texts.push(it.text); });
      } else texts.push(b.text || "");
    });
    const toks = [];
    texts.forEach(function (x) {
      f.parseRichInline(x).forEach(function (tok) {
        toks.push({
          type: tok.type, href: tok.href || tok.target || "",
          text: tok.text || "", alt: tok.alt || "",
          title: tok.title || "",
          kids: (tok.children || []).map(
            function (c) { return c.text || ""; })
            .join("")});
      });
    });
    o[k] = {
      blocks: bs.map(function (b) {
        return {type: b.type, text: b.text || "",
          items: (b.items || []).map(function (it) {
            return {text: it.text || "",
              task: !!it.task}; })}; }),
      toks: toks,
      links: f.extractEntryLinks(t),
      speech: f.readAloudSpeechText(t)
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

        def links(key):
            return [t for t in o[key]["toks"]
                    if t["type"] in ("link", "image",
                                     "linked-image",
                                     "anchor")]

        # Separated full / collapsed forms resolve to
        # the chosen words, list under them, speak them.
        for key in ("wrap", "space", "collapsed",
                    "quote", "nestedQuote", "listWrap",
                    "tableSpace"):
            got = links(key)
            self.assertEqual(len(got), 1, (key, got))
            self.assertEqual(got[0]["href"],
                             "https://example.com", key)
            self.assertEqual(got[0]["kids"], "docs", key)
            self.assertEqual(o[key]["links"], [{
                "href": "https://example.com",
                "label": "docs"}], key)
            self.assertIn("docs", o[key]["speech"], key)
            self.assertNotIn("[docs]", o[key]["speech"],
                             key)
        # Image and linked-image halves separate too.
        img = links("imgWrap")
        self.assertEqual(
            [(t["type"], t["alt"]) for t in img],
            [("image", "alt")], img)
        self.assertIn("Image: alt", o["imgWrap"]["speech"])
        for key in ("linkedOuter", "linkedInner",
                    "linkedSpace"):
            got = links(key)
            self.assertEqual(
                [(t["type"], t["href"]) for t in got],
                [("linked-image", "https://example.com")],
                (key, got))
            self.assertEqual(o[key]["links"], [{
                "href": "https://example.com",
                "label": "alt"}], key)
            self.assertIn("Image: alt", o[key]["speech"],
                          key)
        # Empty label falls back to the title.
        empty = links("empty")
        self.assertEqual(len(empty), 1, empty)
        self.assertEqual(empty[0]["href"],
                         "https://example.com")
        self.assertEqual(o["empty"]["links"], [{
            "href": "https://example.com",
            "label": "Docs title"}])
        self.assertIn("Docs title", o["empty"]["speech"])
        # Full form wins over the shortcut reading;
        # the then-unused shortcut definition stays
        # literal words, its address autolinking as
        # any unused definition does.
        pri = links("priority")
        self.assertEqual(
            (pri[0]["href"], pri[0]["kids"]),
            ("https://example.com", "docs"), pri)
        self.assertNotIn(
            ("https://example.com/docs", "docs"),
            [(t["href"], t["kids"]) for t in pri])
        # Anchor definitions jump as before.
        anch = links("anchor")
        self.assertEqual(
            [(t["href"], t["kids"]) for t in anch],
            [("install", "Install")], anch)
        # Paragraph continuity: consuming the separator
        # line never splits the paragraph that follows.
        self.assertEqual(
            [b["type"] for b in o["continuity"]["blocks"]],
            ["paragraph"])
        self.assertIn("more words",
                      o["continuity"]["blocks"][0]["text"])
        self.assertEqual(
            [(t["href"], t["kids"])
             for t in links("twoRefs")],
            [("https://example.com/b", "a"),
             ("https://example.com/d", "c")])
        # Spoiler-hidden form leaks nowhere.
        self.assertEqual(o["spoiler"]["links"], [])
        self.assertNotIn("docs", o["spoiler"]["speech"])
        self.assertNotIn("example",
                         o["spoiler"]["speech"])
        # Code span stays exact; definition unused.
        code_toks = [t for t in o["code"]["toks"]
                     if t["type"] == "code"]
        self.assertEqual([t["text"] for t in code_toks],
                         ["[docs] [d]"])
        self.assertNotIn(
            "docs", [x["label"] for x in o["code"]["links"]])
        # Escaped label stays literal; the id bracket
        # keeps its own shortcut reading.
        self.assertEqual(
            [t["kids"] for t in links("escaped")], ["d"])
        self.assertIn("\\[docs]",
                      o["escaped"]["blocks"][0]["text"])
        # Blank line, heading and separate list items
        # never fuse into one reference.
        for key in ("blank", "heading"):
            self.assertNotIn(
                "docs",
                [x["label"] for x in o[key]["links"]], key)
            self.assertEqual(
                [t["kids"] for t in links(key)], ["d"], key)
        self.assertEqual(
            [(t["href"], t["kids"])
             for t in links("listItems")],
            [("https://example.com/docs", "docs"),
             ("https://example.com", "d")])
        # Undefined id leaves the shortcut reading and
        # the other bracket literal.
        self.assertEqual(
            [(t["href"], t["kids"])
             for t in links("undefId")],
            [("https://example.com/docs", "docs")])
        self.assertIn("[other]",
                      o["undefId"]["blocks"][0]["text"])
        # Unsafe and credentialed definitions link
        # nowhere and list nothing.
        for key in ("unsafe", "cred"):
            self.assertEqual(links(key), [], key)
            self.assertEqual(o[key]["links"], [], key)
        # A footnote marker after the label is not an
        # id: shortcut resolves, note still speaks.
        self.assertEqual(
            [(t["href"], t["kids"])
             for t in links("footnoteAfter")],
            [("https://example.com", "docs")])
        self.assertIn("Footnote 1: note words",
                      o["footnoteAfter"]["speech"])
        # Task checkbox is not a label.
        self.assertEqual(
            o["task"]["blocks"][0]["items"][0]["task"],
            True)
        self.assertEqual(
            [t["kids"] for t in links("task")], ["d"])


if __name__ == "__main__":
    unittest.main()
