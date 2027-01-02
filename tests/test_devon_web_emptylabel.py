"""Devon web empty-label links.

Before: ``[](https://example.com/docs)`` rendered as
literal markdown soup in both UIs, ``[ ](url)`` was an
invisible link, ``[][d]`` never resolved, an empty
anchor/mailto stayed soup, and read-aloud said
"[](link)" -- while the links panel already knew the
destination. An HTML ``<a href=...>`` with no words
already fell back to its href; markdown did not.

After: an empty or whitespace-only label falls back to
the title when one is named, else the destination
itself (address for mailto, ``#fragment`` for a heading
jump), in render, panel and speech; unsafe destinations
still link nothing and leave no soup.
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
class EmptyLabelTests(unittest.TestCase):
    def test_empty_label_both_uis(self):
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
    empty: "See [](https://example.com/docs) here",
    titled: 'See [](https://example.com "The Docs") here',
    spaced: "See [ ](https://example.com/x) here",
    ref: "See [][d] here\n\n[d]: https://example.com/docs",
    refTitled: "See [][d] here\n\n" +
      '[d]: https://example.com "The Docs"',
    anchor: "Jump [](#install) now\n\n## Install",
    mail: "Mail [](mailto:anu@example.com) now",
    mailLabelled: "Mail [write me](mailto:anu@example.com) now",
    unsafe: "See [](javascript:alert) here",
    code: "Code `[](https://example.com)` stays",
    spoiler: "Hide ||[](https://example.com/secret)|| shown",
    labelled: "See [docs](https://example.com/docs) here"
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
                    if t["type"] in ("link", "anchor")]

        def kid_text(tok):
            return "".join(c.get("text", "")
                           for c in tok.get("children", []))

        for key in ("empty", "titled", "spaced", "ref",
                    "refTitled", "anchor", "mail",
                    "mailLabelled"):
            self.assertNotIn(
                "[](", json.dumps(o[key]["tokens"]), key)
            self.assertNotIn(
                "](", json.dumps(o[key]["tokens"]), key)

        # Empty label: destination itself is the words.
        got = links("empty")
        self.assertEqual(len(got), 1, o["empty"])
        self.assertEqual(got[0]["href"],
                         "https://example.com/docs")
        self.assertEqual(kid_text(got[0]),
                         "https://example.com/docs")
        self.assertEqual(o["empty"]["links"], [{
            "href": "https://example.com/docs",
            "label": "https://example.com/docs"}])
        self.assertEqual(o["empty"]["speech"],
                         "See example.com/docs here")

        # A named title wins as the visible words and
        # stays the tooltip; panel lists under it too.
        got = links("titled")
        self.assertEqual(len(got), 1, o["titled"])
        self.assertEqual(kid_text(got[0]), "The Docs")
        self.assertEqual(got[0].get("title"), "The Docs")
        self.assertEqual(o["titled"]["links"], [{
            "href": "https://example.com",
            "label": "The Docs"}])
        self.assertEqual(o["titled"]["speech"],
                         "See The Docs here")

        # Whitespace-only label is empty, not invisible.
        got = links("spaced")
        self.assertEqual(len(got), 1, o["spaced"])
        self.assertEqual(kid_text(got[0]),
                         "https://example.com/x")
        self.assertEqual(o["spaced"]["speech"],
                         "See example.com/x here")

        # Full reference with empty text resolves and
        # the definition line drops.
        got = links("ref")
        self.assertEqual(len(got), 1, o["ref"])
        self.assertEqual(kid_text(got[0]),
                         "https://example.com/docs")
        self.assertEqual(len(o["ref"]["blocks"]), 1)
        self.assertEqual(o["ref"]["speech"],
                         "See example.com/docs here.")
        got = links("refTitled")
        self.assertEqual(kid_text(got[0]), "The Docs")
        self.assertEqual(o["refTitled"]["speech"],
                         "See The Docs here.")

        # Empty heading jump names its fragment and
        # never lists in the panel.
        got = links("anchor")
        self.assertEqual(len(got), 1, o["anchor"])
        self.assertEqual(got[0]["type"], "anchor")
        self.assertEqual(got[0]["target"], "install")
        self.assertEqual(kid_text(got[0]), "#install")
        self.assertEqual(o["anchor"]["links"], [])
        self.assertEqual(o["anchor"]["speech"],
                         "Jump install now. Install")

        # Mailto: empty label shows the address, a
        # labelled mailto links too.
        got = links("mail")
        self.assertEqual(len(got), 1, o["mail"])
        self.assertEqual(got[0]["href"],
                         "mailto:anu@example.com")
        self.assertEqual(kid_text(got[0]),
                         "anu@example.com")
        self.assertEqual(o["mail"]["speech"],
                         "Mail anu@example.com now")
        got = links("mailLabelled")
        self.assertEqual(len(got), 1, o["mailLabelled"])
        self.assertEqual(kid_text(got[0]), "write me")

        # Unsafe destination: no link, no soup, the
        # panel lists nothing.
        self.assertEqual(links("unsafe"), [])
        self.assertNotIn("[](",
                         json.dumps(o["unsafe"]["tokens"]))
        self.assertEqual(o["unsafe"]["links"], [])

        # Code spans stay exact; a spoiler-hidden empty
        # link neither lists nor speaks its destination.
        self.assertEqual(links("code"), [])
        self.assertIn("[](https://example.com)",
                      json.dumps(o["code"]["tokens"]))
        self.assertEqual(o["spoiler"]["links"], [])
        self.assertNotIn("secret", o["spoiler"]["speech"])
        self.assertNotIn("example.com",
                         o["spoiler"]["speech"])

        # Ordinary labelled links are untouched.
        got = links("labelled")
        self.assertEqual(kid_text(got[0]), "docs")
        self.assertEqual(o["labelled"]["speech"],
                         "See docs here")


if __name__ == "__main__":
    unittest.main()
