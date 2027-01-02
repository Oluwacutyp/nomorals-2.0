"""Devon web multi-line link titles.

Before: a title wrapping over a soft line break broke
the whole construct. A reference definition whose
title opened on the definition line and closed on a
later line never registered: "[docs][d]" stayed
literal, the definition showed as words, the links
panel listed the bare address and read-aloud spoke
the definition. A title opening on the line after
its definition and wrapping showed as a stray quoted
paragraph. An inline link or image title wrapping
the same way souped likewise.

After: a title may wrap over soft line breaks (never
a blank line) in reference definitions -- same-line,
next-line, destination-on-next-line and quoted forms
-- and in inline links, images and linked images,
in render, the links panel and read-aloud alike.
The joined title is one spaced phrase. An unused
definition stays literal whole, an unclosed or
blank-broken title never registers, unsafe and
credentialed destinations link nowhere, and a
spoiler-hidden use leaks neither label nor title.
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
class MultiLineTitleTests(unittest.TestCase):
    def test_multiline_titles_both_uis(self):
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
    refSame: "[docs][d] here\n\n" +
      "[d]: https://example.com \"The full\n" +
      "title here\"",
    refNext: "[docs][d] here\n\n" +
      "[d]: https://example.com\n" +
      "  \"The full\n  title here\"",
    refParen: "[docs][d] here\n\n" +
      "[d]: https://example.com (The full\n" +
      "title here)",
    refSingle: "[docs][d] here\n\n" +
      "[d]: https://example.com 'The full\n" +
      "title here'",
    refThree: "[docs][d] here\n\n" +
      "[d]: https://example.com \"One\n" +
      "two\nthree\"",
    refQuote: "> [docs][d] here\n>\n" +
      "> [d]: https://example.com \"The full\n" +
      "> title here\"",
    refDestNext: "[docs][d] here\n\n[d]:\n" +
      "  https://example.com \"The full\n" +
      "  title here\"",
    refLabelWrap: "[docs][d] here\n\n" +
      "[d\n]: https://example.com \"The full\n" +
      "title here\"",
    empty: "[][d] here\n\n" +
      "[d]: https://example.com \"The full\n" +
      "title here\"",
    imageRef: "![alt][i] here\n\n" +
      "[i]: https://example.com/i.png \"The full\n" +
      "title here\"",
    inline: "[docs](https://example.com " +
      "\"The full\ntitle here\") end",
    inlineSingle: "[docs](https://example.com " +
      "'The full\ntitle here') end",
    inlineParen: "[docs](https://example.com " +
      "(The full\ntitle here)) end",
    inlineEmpty: "[](https://example.com " +
      "\"The full\ntitle here\") end",
    inlineImage: "![alt](http://example.com/i.png " +
      "\"The full\ntitle here\") end",
    linked: "[![alt](https://example.com/i.png)]" +
      "(https://example.com \"The full\n" +
      "title here\") end",
    linkedRef: "[![alt](https://example.com/i.png " +
      "\"Img\ntitle\")][d] end\n\n" +
      "[d]: https://example.com",
    spoiler: "||[docs][d] secret|| end\n\n" +
      "[d]: https://example.com \"Hidden\n" +
      "title words\"",
    unused: "words here\n\n" +
      "[d]: https://example.com \"The full\n" +
      "title here\"",
    blankInside: "[docs][d] here\n\n" +
      "[d]: https://example.com \"The\n\n" +
      "title\"",
    unclosed: "[docs][d] here\n\n" +
      "[d]: https://example.com \"The full\n" +
      "title here",
    trailing: "[docs][d] here\n\n" +
      "[d]: https://example.com \"The full\n" +
      "title here\" extra words",
    unsafe: "[docs][d] here\n\n" +
      "[d]: javascript:alert(1) \"The full\n" +
      "title here\"",
    cred: "[docs][d] here\n\n" +
      "[d]: https://user:pass@example.com " +
      "\"The full\ntitle here\"",
    fenced: "[docs][d] here\n\n```\n" +
      "[d]: https://example.com \"The full\n" +
      "title here\"\n```",
    inlineBlank: "[docs](https://example.com " +
      "\"The\n\ntitle\") end",
    titleUrl: "[docs][d] here\n\n" +
      "[d]: https://example.com \"see " +
      "https://evil.example/x\nmore\"",
    quoteInline: "> [docs](https://example.com " +
      "\"The full\n> title here\") end",
    inlineUnclosed: "[docs](https://example.com " +
      "\"open\nmore) and " +
      "[x](https://example.com/x) end"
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
      } else if (b.type === "quote" ||
                 b.type === "alert" ||
                 b.type === "details") {
        (b.blocks || []).forEach(function (sub) {
          texts.push(sub.text || ""); });
        texts.push(b.text || "");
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
        return {type: b.type, text: b.text || ""}; }),
      texts: texts,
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

        # Reference titles wrapping in every placement
        # resolve whole: chosen words, joined title,
        # panel under the label, speech the label, and
        # no definition words left standing.
        for key in ("refSame", "refNext", "refParen",
                    "refSingle", "refQuote",
                    "refDestNext", "refLabelWrap"):
            got = links(key)
            self.assertEqual(len(got), 1, (key, got))
            self.assertEqual(got[0]["href"],
                             "https://example.com", key)
            self.assertEqual(got[0]["kids"], "docs", key)
            self.assertEqual(got[0]["title"],
                             "The full title here", key)
            self.assertEqual(o[key]["links"], [{
                "href": "https://example.com",
                "label": "docs"}], key)
            self.assertIn("docs", o[key]["speech"], key)
            self.assertNotIn("title here",
                             o[key]["speech"], key)
            self.assertNotIn(
                "[d]:",
                " ".join(o[key]["texts"]), key)
        three = links("refThree")
        self.assertEqual(three[0]["title"],
                         "One two three", three)
        # Empty label falls back to the joined title
        # in render, panel and speech.
        empty = links("empty")
        self.assertEqual(len(empty), 1, empty)
        self.assertEqual(empty[0]["kids"],
                         "The full title here", empty)
        self.assertEqual(o["empty"]["links"], [{
            "href": "https://example.com",
            "label": "The full title here"}])
        self.assertIn("The full title here",
                      o["empty"]["speech"])
        # Image reference with a wrapping title.
        img = links("imageRef")
        self.assertEqual(
            [(t["type"], t["alt"]) for t in img],
            [("image", "alt")], img)
        self.assertIn("Image: alt",
                      o["imageRef"]["speech"])
        self.assertNotIn("title here",
                         o["imageRef"]["speech"])
        # Inline forms wrap the same way.
        for key in ("inline", "inlineSingle",
                    "inlineParen"):
            got = links(key)
            self.assertEqual(len(got), 1, (key, got))
            self.assertEqual(got[0]["kids"], "docs", key)
            self.assertEqual(got[0]["title"],
                             "The full title here", key)
            self.assertEqual(o[key]["links"], [{
                "href": "https://example.com",
                "label": "docs"}], key)
            self.assertNotIn("title here",
                             o[key]["speech"], key)
        inline_empty = links("inlineEmpty")
        self.assertEqual(inline_empty[0]["kids"],
                         "The full title here",
                         inline_empty)
        self.assertIn("The full title here",
                      o["inlineEmpty"]["speech"])
        inline_img = links("inlineImage")
        self.assertEqual(len(inline_img), 1, inline_img)
        self.assertEqual(inline_img[0]["title"],
                         "The full title here", inline_img)
        linked = links("linked")
        self.assertEqual(
            [(t["type"], t["href"], t["title"])
             for t in linked],
            [("linked-image", "https://example.com",
              "The full title here")], linked)
        self.assertEqual(o["linked"]["links"], [{
            "href": "https://example.com",
            "label": "alt"}])
        linked_ref = links("linkedRef")
        self.assertEqual(
            [(t["type"], t["href"]) for t in linked_ref],
            [("linked-image", "https://example.com")],
            linked_ref)
        self.assertEqual(o["linkedRef"]["links"], [{
            "href": "https://example.com",
            "label": "alt"}])
        # Spoiler-hidden use leaks neither label, title
        # nor destination.
        self.assertEqual(o["spoiler"]["links"], [])
        for word in ("docs", "Hidden", "title words",
                     "example"):
            self.assertNotIn(word,
                             o["spoiler"]["speech"], word)
        # Unused definition stays literal whole.
        self.assertIn("title here",
                      " ".join(o["unused"]["texts"]))
        self.assertIn("[d]:",
                      " ".join(o["unused"]["texts"]))
        # Blank-broken, unclosed and trailing-words
        # titles never register.
        for key in ("blankInside", "unclosed",
                    "trailing"):
            self.assertNotIn(
                "docs",
                [x["label"] for x in o[key]["links"]],
                key)
            # The literal definition's bare address
            # autolinks as any unused definition does;
            # the chosen words never link.
            self.assertEqual(
                [t["kids"] for t in links(key)],
                ["https://example.com"],
                (key, links(key)))
        # Unsafe and credentialed link nowhere.
        for key in ("unsafe", "cred"):
            self.assertEqual(links(key), [], key)
            self.assertEqual(o[key]["links"], [], key)
        # A definition inside a fence stays code.
        self.assertEqual(
            [t["kids"] for t in links("fenced")], [])
        self.assertEqual(o["fenced"]["links"], [])
        self.assertNotIn("title here",
                         o["fenced"]["speech"])
        self.assertIn("[d]:",
                      " ".join(o["fenced"]["texts"]))
        # A URL inside a wrapping title lists nowhere;
        # a quoted inline title drops the quote marker.
        self.assertEqual(o["titleUrl"]["links"], [{
            "href": "https://example.com",
            "label": "docs"}])
        self.assertNotIn("evil",
                         o["titleUrl"]["speech"])
        quote_inline = links("quoteInline")
        self.assertEqual(quote_inline[0]["title"],
                         "The full title here",
                         quote_inline)
        # Inline blank-broken title never fuses across
        # paragraphs; an unclosed inline title does not
        # eat the next real link.
        self.assertNotIn(
            "docs",
            [x["label"] for x in o["inlineBlank"]["links"]])
        self.assertEqual(
            [(t["href"], t["kids"])
             for t in links("inlineUnclosed")],
            [("https://example.com",
              "https://example.com"),
             ("https://example.com/x", "x")])


if __name__ == "__main__":
    unittest.main()
