"""Devon web definitions inside a quote resolve.

Before: a reference, footnote or abbreviation
definition written inside the blockquote (or alert)
that uses it -- the shape a quoted docs excerpt
carries -- never registered: ``[docs][d]`` stayed
literal brackets, the definition line showed as
words, the links panel listed the bare address and
speech spoke "[docs][d]. [d]: link".  Footnote and
abbreviation definitions inside a quote souped the
same way.

After: a definition line may carry quote markers
(nested included, wrapped destination/title and
footnote continuation included); it registers and
drops when used, stays literal whole when unused,
and a definition inside fenced code in a quote
stays code.  Panel and speech agree; a
spoiler-hidden use lists and speaks nothing.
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
class QuoteDefTests(unittest.TestCase):
    def test_quote_defs_both_uis(self):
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
  const QREF = "> [docs][d]\n>\n" +
    "> [d]: https://example.com";
  return {
    quoteRef: f.parseRichBlocks(QREF),
    quoteRefLinks: f.extractEntryLinks(QREF),
    quoteRefSpeech: f.readAloudSpeechText(QREF),
    alertRef: f.parseRichBlocks(
      "> [!NOTE]\n> [docs][d]\n>\n" +
      "> [d]: https://example.com"),
    quoteImg: f.parseRichBlocks(
      "> ![alt][i]\n>\n" +
      "> [i]: https://example.com/i.png"),
    quoteWrapDest: f.parseRichBlocks(
      "> [docs][d]\n>\n> [d]:\n" +
      ">   https://example.com"),
    quoteWrapTitle: f.parseRichBlocks(
      "> [docs][d]\n>\n" +
      "> [d]: https://example.com\n" +
      ">   \"the title\""),
    quoteAngle: f.parseRichBlocks(
      "> [docs][d]\n>\n" +
      "> [d]: <https://example.com/my file.pdf>"),
    nestedRef: f.parseRichBlocks(
      "> outer\n> > [docs][d]\n> >\n" +
      "> > [d]: https://example.com\n> back"),
    quoteFoot: f.parseRichBlocks(
      "> Text[^1] end\n>\n> [^1]: note words"),
    quoteFootSpeech: f.readAloudSpeechText(
      "> Text[^1] end\n>\n> [^1]: note words"),
    quoteFootCont: f.parseRichBlocks(
      "> Text[^1]\n>\n> [^1]: first part\n" +
      ">     second part"),
    alertFoot: f.parseRichBlocks(
      "> [!NOTE]\n> Text[^1]\n>\n> [^1]: note"),
    quoteAbbr: f.parseRichBlocks(
      "> HTML here\n>\n> *[HTML]: HyperText Markup"),
    quoteAbbrSpeech: f.readAloudSpeechText(
      "> HTML here\n>\n> *[HTML]: HyperText Markup"),
    unusedRef: f.parseRichBlocks(
      "> words only\n>\n> [d]: https://example.com"),
    unusedFoot: f.parseRichBlocks(
      "> words only\n>\n> [^1]: note words"),
    unusedAbbr: f.parseRichBlocks(
      "> words only\n>\n> *[HTML]: HyperText"),
    spoilerRef: f.parseRichBlocks(
      "> ||[docs][d]||\n>\n" +
      "> [d]: https://example.com"),
    spoilerLinks: f.extractEntryLinks(
      "> ||[docs][d]||\n>\n" +
      "> [d]: https://example.com"),
    spoilerSpeech: f.readAloudSpeechText(
      "> ||[docs][d]||\n>\n" +
      "> [d]: https://example.com"),
    fencedRef: f.parseRichBlocks(
      "> ```\n> [d]: https://example.com\n> ```\n\n" +
      "[docs][d]"),
    fencedFoot: f.parseRichBlocks(
      "> ```\n> [^1]: note\n> ```\n\nText[^1]"),
    codeSpanRef: f.parseRichBlocks(
      "> `[docs][d]`\n>\n> [d]: https://example.com"),
    unsafeRef: f.parseRichBlocks(
      "> [docs][d]\n>\n> [d]: javascript:alert(1)"),
    outsideUse: f.parseRichBlocks(
      "> quoted words\n>\n" +
      "> [d]: https://example.com\n\n[docs][d]"),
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
        self.assertEqual(got["quoteRef"], [
            {"type": "quote",
             "text": "[docs](https://example.com)\n"}])
        self.assertEqual(got["quoteRefLinks"], [
            {"href": "https://example.com",
             "label": "docs"}])
        self.assertEqual(got["quoteRefSpeech"], "docs.")
        self.assertEqual(got["alertRef"][0]["type"],
                         "alert")
        self.assertEqual(
            got["alertRef"][0]["text"],
            "[docs](https://example.com)\n")
        self.assertIn("![alt](https://example.com/i.png)",
                      got["quoteImg"][0]["text"])
        self.assertIn("[docs](https://example.com)",
                      got["quoteWrapDest"][0]["text"])
        self.assertIn(
            '[docs](https://example.com "the title")',
            got["quoteWrapTitle"][0]["text"])
        self.assertIn(
            "[docs](https://example.com/my%20file.pdf)",
            got["quoteAngle"][0]["text"])
        self.assertIn("[docs](https://example.com)",
                      got["nestedRef"][0]["text"])
        self.assertNotIn("[d]:",
                         got["nestedRef"][0]["text"])
        # Footnote marker sentinel + notes block.
        self.assertEqual(got["quoteFoot"][-1], {
            "type": "footnotes",
            "items": [{"num": 1, "text": "note words"}]})
        self.assertNotIn("[^1]:",
                         got["quoteFoot"][0]["text"])
        self.assertEqual(
            got["quoteFootSpeech"],
            "Text (footnote 1) end. "
            "Footnote 1: note words")
        self.assertEqual(
            got["quoteFootCont"][-1]["items"][0]["text"],
            "first part second part")
        self.assertEqual(got["alertFoot"][-1], {
            "type": "footnotes",
            "items": [{"num": 1, "text": "note"}]})
        self.assertNotIn("*[HTML]:",
                         got["quoteAbbr"][0]["text"])
        self.assertIn("HyperText Markup",
                      got["quoteAbbr"][0]["text"])
        self.assertEqual(
            got["quoteAbbrSpeech"],
            "HTML (HyperText Markup) here.")
        # Unused definitions stay literal whole.
        self.assertIn("[d]: https://example.com",
                      got["unusedRef"][0]["text"])
        self.assertIn("[^1]: note words",
                      got["unusedFoot"][0]["text"])
        self.assertIn("*[HTML]: HyperText",
                      got["unusedAbbr"][0]["text"])
        # Spoiler-hidden use: definition drops with
        # the use, nothing lists or speaks.
        self.assertNotIn("[d]:",
                         got["spoilerRef"][0]["text"])
        self.assertEqual(got["spoilerLinks"], [])
        self.assertEqual(got["spoilerSpeech"],
                         "Spoiler hidden.")
        # Fenced code in a quote stays code.
        self.assertIn("[d]: https://example.com",
                      got["fencedRef"][0]["text"])
        self.assertEqual(got["fencedRef"][1]["text"],
                         "[docs][d]")
        self.assertIn("[^1]: note",
                      got["fencedFoot"][0]["text"])
        # Code-span use does not consume the def.
        self.assertIn("[d]: https://example.com",
                      got["codeSpanRef"][0]["text"])
        # Unsafe destination never registers.
        self.assertIn("[docs][d]",
                      got["unsafeRef"][0]["text"])
        # A definition in a quote is document-wide,
        # as markdown has it.
        self.assertEqual(got["outsideUse"][-1]["text"],
                         "[docs](https://example.com)")


if __name__ == "__main__":
    unittest.main()
