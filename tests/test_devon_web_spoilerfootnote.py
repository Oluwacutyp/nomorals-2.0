"""Devon web spoiler-hidden footnote notes stay hidden.

Before: a footnote marker inside a spoiler hid the
marker, but its note rendered uncovered in the
footnotes list at the foot of the message, speech
spoke the note words, and a link inside the note
listed in the links panel -- the spoiler defeated
by its own footnote.  A marker first inside the
spoiler also leaked the hidden words in speech.

After: a note referenced only from inside spoilers
carries a hidden flag; the list shows it behind a
Spoiler reveal, speech says the footnote is hidden,
and its links never list.  A note also referenced
visibly stays visible whole, and code, escaped,
fenced and unclosed forms stay literal.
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
class SpoilerFootnoteTests(unittest.TestCase):
    def test_spoiler_footnote_both_uis(self):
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
const cases = {
  hidden: "||secret[^1]|| end\n\n[^1]: hidden note words",
  mixed: "visible[^1] and ||secret[^2]||\n\n" +
    "[^1]: shown note\n[^2]: hidden note",
  visibleToo: "||secret[^1]|| and visible[^1]\n\n" +
    "[^1]: note words",
  hiddenLink: "||secret[^1]||\n\n" +
    "[^1]: see [docs](https://example.com/secret)",
  visibleLink: "Text[^1]\n\n" +
    "[^1]: see [docs](https://example.com/secret)",
  hiddenBare: "||secret[^1]||\n\n" +
    "[^1]: https://example.com/secret",
  markerFirst: "||[^1] secret words|| end\n\n" +
    "[^1]: hidden note",
  markerOnly: "||[^1]||\n\n[^1]: hidden note",
  nested: "||outer ||inner[^1]|| end||\n\n" +
    "[^1]: hidden note",
  wrapped: "||secret words\nmore[^1] here|| end\n\n" +
    "[^1]: hidden note",
  quote: "> ||secret[^1]||\n>\n> [^1]: hidden note",
  heading: "## Title ||secret[^1]||\n\n" +
    "[^1]: hidden note",
  notePipe: "||secret[^1]||\n\n[^1]: a || b",
  noteSpoiler: "||secret[^1]||\n\n" +
    "[^1]: ||inner|| tail",
  codeUse: "`[^1]` and ||secret[^1]||\n\n" +
    "[^1]: hidden note",
  escapedUse: "\\[^1] and ||secret[^1]||\n\n" +
    "[^1]: hidden note",
  unclosed: "||secret[^1] end\n\n[^1]: note words",
  fenceSpoiler: "```\n||code||\n```\n\n" +
    "Text[^1]\n\n[^1]: note words",
  codeSpoiler: "`||code||` Text[^1]\n\n[^1]: note words",
  codeFirst: "||`x` secret[^1]||\n\n" +
    "[^1]: see [docs](https://example.com/secret)",
  plain: "Text[^1] end\n\n[^1]: note words",
};
const out = blocks.map(function (src) {
  const f = new Function(src +
    "\nfunction stampParts() { return null; }" +
    ";return {parseRichBlocks, extractEntryLinks," +
    " readAloudSpeechText};")();
  const r = {};
  for (const k in cases) {
    r[k] = { blocks: f.parseRichBlocks(cases[k]),
      links: f.extractEntryLinks(cases[k]),
      speech: f.readAloudSpeechText(cases[k]) };
  }
  return r;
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

        def notes(case):
            for block in got[case]["blocks"]:
                if block["type"] == "footnotes":
                    return block["items"]
            return []

        self.assertEqual(notes("hidden"), [{
            "num": 1, "text": "hidden note words",
            "hidden": True}])
        self.assertEqual(
            got["hidden"]["speech"],
            "Spoiler hidden. end. "
            "Footnote 1: Spoiler hidden.")
        self.assertEqual(notes("mixed"), [
            {"num": 1, "text": "shown note"},
            {"num": 2, "text": "hidden note",
             "hidden": True}])
        self.assertEqual(
            got["mixed"]["speech"],
            "visible (footnote 1) and Spoiler hidden. "
            "Footnote 1: shown note. "
            "Footnote 2: Spoiler hidden.")
        self.assertEqual(notes("visibleToo"), [
            {"num": 1, "text": "note words"}])
        self.assertIn("Footnote 1: note words",
                      got["visibleToo"]["speech"])
        self.assertEqual(got["hiddenLink"]["links"], [])
        self.assertNotIn("docs",
                         got["hiddenLink"]["speech"])
        self.assertEqual(got["visibleLink"]["links"], [{
            "href": "https://example.com/secret",
            "label": "docs"}])
        self.assertEqual(got["hiddenBare"]["links"], [])
        for case in ("markerFirst", "markerOnly",
                     "nested", "wrapped", "quote",
                     "heading", "notePipe", "noteSpoiler",
                     "codeUse", "escapedUse"):
            self.assertTrue(
                notes(case) and
                notes(case)[0].get("hidden") is True,
                case + " note must be hidden: " +
                json.dumps(notes(case)))
            self.assertNotIn(
                "hidden note", got[case]["speech"], case)
            self.assertNotIn(
                "secret words", got[case]["speech"], case)
        self.assertEqual(notes("unclosed"), [
            {"num": 1, "text": "note words"}])
        self.assertEqual(notes("fenceSpoiler"), [
            {"num": 1, "text": "note words"}])
        self.assertEqual(notes("codeSpoiler"), [
            {"num": 1, "text": "note words"}])
        self.assertTrue(
            notes("codeFirst")[0].get("hidden") is True)
        self.assertEqual(got["codeFirst"]["links"], [])
        self.assertNotIn("docs",
                         got["codeFirst"]["speech"])
        self.assertEqual(notes("plain"), [
            {"num": 1, "text": "note words"}])
        self.assertEqual(
            got["plain"]["speech"],
            "Text (footnote 1) end. Footnote 1: note words")
        # The DOM list must put a hidden note behind
        # the same Spoiler reveal as inline spoilers.
        for source in (JS, CONSOLE):
            self.assertIn("item.hidden", source)
