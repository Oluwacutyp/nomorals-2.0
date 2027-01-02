"""Devon web heading slug must not leak spoiler words.

Before: ``## Secret ||hidden words|| end`` minted anchor
``secret-hidden-words-end`` -- the hidden words rode the
DOM id where anyone inspecting the heading (or guessing
the contents-list jump) could read them without ever
tapping reveal, while speech and the links panel hid
them.  A spoiler inside a link label, a nested spoiler
and a spoiler-only heading leaked the same way.  The
slug also joined wrapped setext / tabbed heading words
(``title-herecontinued``, ``tabhere-now``) and dropped
a shortcode name inside a multi-backtick code span
(``run--x-now``) where the code renders it literally.

After: the slug comes from visible words only -- a
spoiler drops out whole (code-span, escaped, unclosed
and logical-or pipes stay literal), wrapped/tabbed
words join with a hyphen, and code-span shortcodes
stay literal at any tick run, in both UIs.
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
class SpoilerSlugTests(unittest.TestCase):
    def test_spoiler_slug_no_leak_both_uis(self):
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
    ";return {parseRichBlocks, extractEntryLinks," +
    " readAloudSpeechText};")();
  function anchors(text) {
    return f.parseRichBlocks(text)
      .filter(function (b) { return b.type === "heading"; })
      .map(function (b) { return b.anchor; });
  }
  return {
    plain: anchors("## Secret ||hidden words|| end"),
    jump: anchors(
      "## Plan ||launch codes|| details\n\n" +
      "[jump](#plan--details)"),
    only: anchors("## ||only hidden||"),
    inLabel: anchors(
      "## See [the ||hidden|| guide]" +
      "(https://example.com) now"),
    nested: anchors(
      "## Nested ||outer ||inner|| end|| tail"),
    joined: anchors("## Word||joined||tail end"),
    withLink: anchors(
      "## Spoiler ||[hidden link]" +
      "(https://example.com)|| end"),
    codeSpan: anchors("## Run `||literal||` now"),
    multiCode: anchors("## Multi ``||literal||`` now"),
    escaped: anchors(
      "## Escaped \\|\\|not spoiler\\|\\| end"),
    unclosed: anchors("## Unclosed ||hidden words"),
    logical: anchors("## Logical a || b end"),
    empty: anchors("## Empty |||| end"),
    setext: anchors("Title here\ncontinued\n==="),
    tabbed: anchors("## Tab\there now"),
    multiTick: anchors("## Run ``:rocket: x`` now"),
    tickInside: anchors("## Code ``a ` :rocket:`` now"),
    rendered: anchors("## Launch :rocket: day"),
    dup: anchors(
      "## Secret ||one|| end\n\n## Secret ||two|| end"),
    links: f.extractEntryLinks(
      "## Secret ||hidden words|| end"),
    speech: f.readAloudSpeechText(
      "## Secret ||hidden words|| end")
  };
});
console.log(JSON.stringify(out));
"""
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        both = json.loads(result.stdout)
        self.assertEqual(both[0], both[1],
                         "both UIs must agree")
        got = both[0]
        self.assertEqual(got["plain"], ["secret--end"])
        self.assertEqual(got["jump"], ["plan--details"])
        self.assertEqual(got["only"], [""])
        self.assertEqual(got["inLabel"],
                         ["see-the--guide-now"])
        self.assertEqual(got["nested"], ["nested--tail"])
        self.assertEqual(got["joined"], ["wordtail-end"])
        self.assertEqual(got["withLink"], ["spoiler--end"])
        self.assertEqual(got["codeSpan"],
                         ["run-literal-now"])
        self.assertEqual(got["multiCode"],
                         ["multi-literal-now"])
        self.assertEqual(got["escaped"],
                         ["escaped-not-spoiler-end"])
        self.assertEqual(got["unclosed"],
                         ["unclosed-hidden-words"])
        self.assertEqual(got["logical"],
                         ["logical-a--b-end"])
        self.assertEqual(got["empty"], ["empty--end"])
        self.assertEqual(got["setext"],
                         ["title-here-continued"])
        self.assertEqual(got["tabbed"], ["tab-here-now"])
        self.assertEqual(got["multiTick"],
                         ["run-rocket-x-now"])
        self.assertEqual(got["tickInside"],
                         ["code-a--rocket-now"])
        self.assertEqual(got["rendered"], ["launch--day"])
        self.assertEqual(got["dup"],
                         ["secret--end", "secret--end"])
        self.assertEqual(got["links"], [])
        self.assertEqual(got["speech"],
                         "Secret Spoiler hidden. end")


if __name__ == "__main__":
    unittest.main()
