"""Devon web heading slug / duplicate anchor allocation.

Before: a contents list copied from GitHub could not
jump to a repeated heading -- the second ``## Notes``
got DOM id suffix ``-2`` (third ``-3``) where GitHub
uses ``-1`` (then ``-2``), so ``[b](#notes-1)`` was a
dead no-op; a slug collision (``Notes`` / ``Notes 1`` /
``Notes``) minted the same id twice.  The slug itself
also carried invisible machinery: an abbreviation's
expansion (``htmlhypertext-markup-guide``), a footnote
marker digit (``title1-end``), a linked image's
destination (``althttpsexamplecom-title``) and an emoji
shortcode's name (``launch-rocket-day`` for a rendered
rocket), so the obvious ``#html-guide`` / ``#title-end``
/ ``#alt-title`` / ``#launch--day`` jumps all missed.

After: slugs come from the visible heading words only,
and duplicate anchors allocate GitHub-style unique ids
(``notes``, ``notes-1``, ``notes-2``; collisions skip
taken ids) in both UIs.  Explicit ``{#id}`` duplicates
allocate the same way.  Speech and the links panel are
unchanged: internal jumps never list.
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
class HeadingSlugTests(unittest.TestCase):
    def test_heading_slug_and_dup_allocation_both_uis(self):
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
        # DOM wiring: both UIs allocate through the shared
        # helper; the old off-by-one suffix is gone.
        for source in (JS, CONSOLE):
            self.assertTrue("richHeadingAnchorId(" in source)
            self.assertTrue("seenHead" not in source)
        script = r"""
const blocks = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    "\nfunction stampParts() { return null; }" +
    ";return {parseRichBlocks, extractEntryLinks," +
    " readAloudSpeechText, richHeadingAnchorId};")();
  const cases = {
    dup: "[a](#notes) [b](#notes-1) [c](#notes-2)\n\n" +
      "## Notes\n\nx\n\n## Notes\n\ny\n\n## Notes\n\nz",
    abbr: "## HTML guide\n\n" +
      "*[HTML]: HyperText Markup\n\n[jump](#html-guide)",
    linkedImg: "## [![alt words]" +
      "(https://example.com/l.png)]" +
      "(https://example.com) Title\n\n" +
      "[jump](#alt-words-title)",
    foot: "## Title[^1] end\n\n[^1]: note\n\n" +
      "[jump](#title-end)",
    emoji: "## Launch :rocket: day\n\n" +
      "[jump](#launch--day)",
    emojiCode: "## Run `:rocket:` now\n\n" +
      "[jump](#run-rocket-now)",
    plain: "## Usage & Tips\n\n[jump](#usage--tips)"
  };
  const o = {};
  Object.keys(cases).forEach(function (k) {
    const t = cases[k];
    o[k] = {
      anchors: f.parseRichBlocks(t)
        .filter(function (b) {
          return b.type === "heading"; })
        .map(function (b) { return b.anchor; }),
      links: f.extractEntryLinks(t),
      speech: f.readAloudSpeechText(t)
    };
  });
  // Allocation: GitHub order, collisions skip taken
  // ids, explicit-id duplicates and prototype names.
  function alloc(bases) {
    const seen = {};
    return bases.map(function (b) {
      return f.richHeadingAnchorId(seen, b); });
  }
  o.allocDup = alloc(["notes", "notes", "notes"]);
  o.allocCollide = alloc(["notes", "notes-1", "notes"]);
  o.allocExplicit = alloc(["same", "same"]);
  o.allocProto = alloc(["constructor", "constructor",
                        "toString"]);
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
        self.assertEqual(o["dup"]["anchors"],
                         ["notes", "notes", "notes"])
        self.assertEqual(o["allocDup"],
                         ["notes", "notes-1", "notes-2"])
        self.assertEqual(o["allocCollide"],
                         ["notes", "notes-1", "notes-2"])
        self.assertEqual(o["allocExplicit"],
                         ["same", "same-1"])
        self.assertEqual(o["allocProto"],
                         ["constructor", "constructor-1",
                          "toString"])
        # Slug from visible words only.
        self.assertEqual(o["abbr"]["anchors"],
                         ["html-guide"])
        self.assertEqual(o["linkedImg"]["anchors"],
                         ["alt-words-title"])
        self.assertEqual(o["foot"]["anchors"],
                         ["title-end"])
        self.assertEqual(o["emoji"]["anchors"],
                         ["launch--day"])
        # A shortcode inside code stays literal words.
        self.assertEqual(o["emojiCode"]["anchors"],
                         ["run-rocket-now"])
        self.assertEqual(o["plain"]["anchors"],
                         ["usage--tips"])
        # Internal jumps never list; speech keeps words.
        for case in ("dup", "abbr", "foot",
                     "emoji", "plain"):
            self.assertEqual(o[case]["links"], [], case)
        # The linked image's real destination still lists.
        self.assertEqual(
            [x["href"] for x in o["linkedImg"]["links"]],
            ["https://example.com"])
        self.assertIn("HTML (HyperText Markup) guide",
                      o["abbr"]["speech"])
        self.assertIn("Title (footnote 1) end",
                      o["foot"]["speech"])


if __name__ == "__main__":
    unittest.main()
