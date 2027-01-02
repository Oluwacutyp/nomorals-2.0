"""Devon web heading anchors / in-message TOC links.

Before: ``## Install {#install}`` rendered the attribute
as literal soup in both UIs and speech, a table-of-contents
link ``[Install](#install)`` was dead plain words, and a
plain heading had no anchor at all, so a long Devon's
own contents list could never jump anywhere.

After: heading attributes strip (the id is kept), every
heading carries a GitHub-style slug anchor, and an
in-message ``#target`` link (inline, reference or HTML)
becomes an anchor token that scrolls to that heading in
the same message -- never touching the address bar hash
the app router owns.  Speech speaks heading and label
words only; the links panel never lists internal jumps.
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
CSS = (ROOT / "web/vercel/styles.css").read_text()


def _grab(source, start, end):
    match = re.search(re.escape(start) + r".*?" +
                      re.escape(end), source, re.S)
    assert match, start
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class HeadingAnchorTests(unittest.TestCase):
    def test_heading_anchor_both_uis(self):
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
        # Render wiring: anchor token + heading id, both UIs.
        for source in (JS, CONSOLE):
            self.assertTrue('t.type === "anchor"' in source)
            self.assertTrue("b.anchor" in source)
            self.assertTrue("scrollIntoView" in source)
        self.assertTrue(".chat-rich-anchor" in CSS)
        self.assertTrue(".richanchor" in CONSOLE)
        script = r"""
const blocks = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    "\nfunction stampParts() { return null; }" +
    ";return {parseRichBlocks, parseRichInline," +
    " extractEntryLinks, readAloudSpeechText};")();
  const cases = {
    toc: "- [Install](#install)\n" +
      "- [Usage & Tips](#usage--tips)\n\n" +
      "## Install\n\nsteps\n\n## Usage & Tips\n\ntips",
    attrId: "## Install Guide {#install}\n\n" +
      "[jump](#install) now",
    attrClass: "## Title {.big #main .wide}\n\n" +
      "[go](#main)",
    attrClassOnly: "## Plain Head {.big}\n\n" +
      "[go](#plain-head)",
    attrKey: "## Head {#h data-x=1}\n\n[go](#h)",
    notAttr: "## Set {1, 2} notation\n\nbody",
    setext: "Install Guide {#install}\n===\n\n" +
      "[jump](#install)",
    htmlHead: "<h2 id=\"install\">Install</h2>\n\n" +
      "[jump](#install)",
    htmlAnchor: "See <a href=\"#install\">the " +
      "install step</a>.\n\n## Install\n\nx",
    refAnchor: "[Install][i] first\n\n" +
      "[i]: #install\n\n## Install\n\nx",
    slugForms: "## What's new: v2.0 (beta)!\n\n" +
      "[go](#whats-new-v20-beta)",
    dupHead: "## Notes\n\na\n\n## Notes\n\nb",
    spoilerAnchor: "||[hidden](#install)|| shown\n\n" +
      "## Install\n\nx",
    codeSpan: "`[x](#install)` plain words",
    badTarget: "[x](#) [y](#a b) [z](javascript:alert) " +
      "[w](#install\"onclick)",
    external: "[docs](https://example.com/#install) " +
      "and [jump](#install)\n\n## Install\n\nx",
    quoteHead: "> ## Quoted {#q}\n> body\n\n[go](#q)"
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
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1],
                         "both UIs must agree")
        o = results[0]

        def heads(case):
            return [b for b in o[case]["blocks"]
                    if b["type"] == "heading"]

        def flat_tokens(case):
            toks = []

            def walk(ts):
                for t in ts:
                    toks.append(t)
                    walk(t.get("children") or [])
            for group in o[case]["tokens"]:
                walk(group)
            return toks

        def anchors(case):
            return [t for t in flat_tokens(case)
                    if t["type"] == "anchor"]

        # TOC: plain headings slug, jumps are anchors.
        self.assertEqual(
            [h.get("anchor") for h in heads("toc")],
            ["install", "usage--tips"])
        self.assertEqual(
            [a["target"] for a in anchors("toc")],
            ["install", "usage--tips"])
        self.assertEqual(o["toc"]["links"], [])
        self.assertNotIn("#", o["toc"]["speech"])
        # Explicit id: attribute strips everywhere.
        self.assertEqual(heads("attrId")[0]["text"],
                         "Install Guide")
        self.assertEqual(heads("attrId")[0]["anchor"],
                         "install")
        self.assertEqual(
            [a["target"] for a in anchors("attrId")],
            ["install"])
        self.assertNotIn("{#", o["attrId"]["speech"])
        self.assertNotIn("install}",
                         o["attrId"]["speech"])
        # Class/id attribute blocks.
        self.assertEqual(heads("attrClass")[0]["text"],
                         "Title")
        self.assertEqual(heads("attrClass")[0]["anchor"],
                         "main")
        self.assertEqual(heads("attrClassOnly")[0]["text"],
                         "Plain Head")
        self.assertEqual(
            heads("attrClassOnly")[0]["anchor"],
            "plain-head")
        self.assertEqual(heads("attrKey")[0]["anchor"],
                         "h")
        # A brace group that is not attributes stays.
        self.assertEqual(heads("notAttr")[0]["text"],
                         "Set {1, 2} notation")
        # Setext + HTML headings carry the id too.
        self.assertEqual(heads("setext")[0]["text"],
                         "Install Guide")
        self.assertEqual(heads("setext")[0]["anchor"],
                         "install")
        self.assertNotIn("{#", o["setext"]["speech"])
        self.assertEqual(heads("htmlHead")[0]["anchor"],
                         "install")
        # HTML + reference anchor forms resolve.
        self.assertEqual(
            [a["target"] for a in anchors("htmlAnchor")],
            ["install"])
        self.assertEqual(
            [a["target"] for a in anchors("refAnchor")],
            ["install"])
        self.assertEqual(o["refAnchor"]["links"], [])
        # GitHub-style slug punctuation.
        self.assertEqual(heads("slugForms")[0]["anchor"],
                         "whats-new-v20-beta")
        # Duplicate headings keep the same slug here;
        # the DOM layer suffixes later ids.
        self.assertEqual(
            [h.get("anchor") for h in heads("dupHead")],
            ["notes", "notes"])
        # Spoiler-hidden anchor stays inside the spoiler.
        spoil = [t for t in flat_tokens("spoilerAnchor")
                 if t["type"] == "spoiler"]
        self.assertTrue(spoil)
        self.assertEqual(
            [a["target"] for a in anchors("spoilerAnchor")],
            ["install"])
        # Code never becomes a heading or anchor.
        self.assertEqual(heads("codeSpan"), [])
        self.assertEqual(anchors("codeSpan"), [])
        # Junk targets never become anchors.
        self.assertEqual(anchors("badTarget"), [])
        # External fragment links stay external + listed;
        # the internal jump is not listed.
        self.assertEqual(
            [a["target"] for a in anchors("external")],
            ["install"])
        self.assertEqual(
            [x["href"] for x in o["external"]["links"]],
            ["https://example.com/#install"])
        # Heading inside a quote keeps its anchor text.
        quote = [b for b in o["quoteHead"]["blocks"]
                 if b["type"] == "quote"]
        self.assertTrue(quote)
        self.assertIn("## Quoted {#q}", quote[0]["text"])


if __name__ == "__main__":
    unittest.main()
