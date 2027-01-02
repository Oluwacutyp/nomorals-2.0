"""Devon web reference links wrapped over a line.

Before: audit173 let an inline link label wrap over a
soft line break, but a reference form could not -- the
resolver worked line by line, so "[docs\\nmore][d]"
rendered literal brackets plus a link labelled "d",
the links panel listed it under "d", and read-aloud
spoke "[docs. more]d."  Wrapped ids, shortcut and
collapsed forms, reference-image alt text, linked
reference images and a wrapped definition label all
souped the same way, and a reference inside a fenced
code block was rewritten in place.

After: a reference construct may wrap over soft line
breaks (never a blank line) in render, the links
panel and read-aloud alike; code spans, fenced code,
escaped forms and blank-line spans stay literal, and
a spoiler-hidden reference lists and speaks nothing.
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
class RefWrappedTests(unittest.TestCase):
    def test_wrapped_reference_forms_both_uis(self):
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
    label: "[docs\nmore][d]\n\n[d]: https://example.com",
    id: "[docs][d\nmore]\n\n[d more]: https://example.com",
    shortcut: "[docs\nmore]\n\n" +
      "[docs more]: https://example.com",
    collapsed: "[docs\nmore][]\n\n" +
      "[docs more]: https://example.com",
    image: "![alt\nwords][i]\n\n" +
      "[i]: https://example.com/i.png",
    linked: "[![alt\nwords][i]][d]\n\n" +
      "[i]: https://example.com/i.png\n" +
      "[d]: https://example.com",
    defLabel: "[docs][docs more]\n\n" +
      "[docs\nmore]: https://example.com",
    multi: "[one\ntwo\nthree][d]\n\n" +
      "[d]: https://example.com",
    blank: "[docs\n\nmore][d]\n\n" +
      "[d]: https://example.com",
    code: "`[docs\nmore][d]`\n\n" +
      "[d]: https://example.com",
    fence: "```\n[docs\nmore][d]\n```\n\n" +
      "[d]: https://example.com",
    escaped: "\\[docs\nmore][d]\n\n" +
      "[d]: https://example.com",
    spoiler: "||[docs\nmore][d]||\n\n" +
      "[d]: https://example.com",
    undef: "[docs\nmore][missing]"
  };
  const o = {};
  Object.keys(cases).forEach(function (k) {
    const t = cases[k];
    const bs = f.parseRichBlocks(t);
    const toks = [];
    bs.forEach(function (b) {
      const texts = b.type === "list"
        ? b.items.map(function (it) { return it.text; })
        : [b.text || ""];
      texts.forEach(function (x) {
        f.parseRichInline(x).forEach(function (tok) {
          toks.push({
            type: tok.type, href: tok.href || "",
            text: tok.text || "", alt: tok.alt || "",
            kids: (tok.children || []).map(
              function (c) { return c.text || ""; })
              .join("")});
        });
      });
    });
    o[k] = {
      blocks: bs.map(function (b) {
        return {type: b.type, text: b.text || ""}; }),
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
                                     "linked-image")]

        # Wrapped label / id / shortcut / collapsed /
        # definition label all resolve to the chosen
        # words, list under them and speak them.
        for key, words in (
                ("label", "docs more"), ("id", "docs"),
                ("shortcut", "docs more"),
                ("collapsed", "docs more"),
                ("defLabel", "docs"),
                ("multi", "one two three")):
            got = links(key)
            self.assertEqual(len(got), 1, (key, got))
            self.assertEqual(got[0]["href"],
                             "https://example.com", key)
            self.assertEqual(
                " ".join(got[0]["kids"].split()), words, key)
            self.assertEqual(o[key]["links"], [{
                "href": "https://example.com",
                "label": words}], key)
            self.assertIn(words, o[key]["speech"], key)
            self.assertNotIn("[d]", o[key]["speech"], key)
        # Reference image alt wraps; linked reference
        # image resolves whole to its destination.
        img = links("image")
        self.assertEqual(len(img), 1, img)
        self.assertEqual(" ".join(img[0]["alt"].split()),
                         "alt words")
        self.assertIn("Image: alt words",
                      o["image"]["speech"])
        linked = links("linked")
        self.assertEqual(
            [(t["type"], t["href"]) for t in linked],
            [("linked-image", "https://example.com")],
            linked)
        self.assertEqual(o["linked"]["links"], [{
            "href": "https://example.com",
            "label": "alt words"}])
        self.assertIn("Image: alt words",
                      o["linked"]["speech"])
        # Blank-line spans never fuse into a reference.
        self.assertNotIn(
            "docs more",
            [x["label"] for x in o["blank"]["links"]])
        # Code span and fenced code stay exact: the
        # definition is then unused and stays visible,
        # listing only as its own raw address.
        code_toks = [t for t in o["code"]["toks"]
                     if t["type"] == "code"]
        self.assertEqual(
            [t["text"] for t in code_toks],
            ["[docs more][d]"])
        self.assertIn("[docs\nmore][d]",
                      o["fence"]["blocks"][0]["text"])
        self.assertNotIn("docs more",
                         o["fence"]["speech"])
        # Escaped form stays literal words in render
        # too: no link labelled "d", definition unused.
        self.assertEqual(
            [t["kids"] for t in links("escaped")],
            ["https://example.com"])
        self.assertIn("\\[docs\nmore][d]",
                      o["escaped"]["blocks"][0]["text"])
        self.assertNotIn(
            "docs more",
            [x["label"] for x in o["escaped"]["links"]])
        self.assertIn("docs more", o["escaped"]["speech"])
        # Spoiler-hidden reference leaks nowhere.
        self.assertEqual(o["spoiler"]["links"], [])
        self.assertNotIn("docs", o["spoiler"]["speech"])
        self.assertNotIn("example", o["spoiler"]["speech"])
        # Undefined wrapped reference stays literal.
        self.assertEqual(links("undef"), [])
        self.assertEqual(o["undef"]["links"], [])


if __name__ == "__main__":
    unittest.main()
