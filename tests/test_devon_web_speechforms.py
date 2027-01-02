"""Devon web read-aloud forms: footnotes, angle
autolinks, underscore emphasis, closing hashes.

Before: render showed a superscript footnote marker
and a notes list, but read-aloud spoke the raw
markdown -- "Text[^1] end. [^1]: note text". An
angle autolink <https://example.com/path> or
<bob@example.com> was dropped from speech entirely
("see end"), underscore emphasis spoke its markers
("_em_ strong _both_"), and an ATX heading's
closing hashes were spoken ("Title ##") even
though render strips them.

After: speech matches render -- a used footnote
marker speaks as "(footnote N)" numbered by first
reference like the notes list, the notes speak at
the end as "Footnote N: ..." with their links,
code and spoilers handled by the usual passes, an
unused/undefined/escaped/code-span footnote form
stays literal words, angle autolinks speak their
address, underscore emphasis speaks its words
(snake_case untouched), and ATX closing hashes
never speak while a #tag or setext hashes stay.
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
class SpeechFormsTests(unittest.TestCase):
    def test_speech_forms_both_uis(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join([
                _grab(source, "/* code-render:start",
                      "/* code-render:end */"),
                _grab(source, "/* code-panel:start",
                      "/* code-panel:end */"),
                _grab(source, "/* rich-render:start",
                      "/* rich-render:end */"),
                _grab(source, "/* links-panel:start",
                      "/* links-panel:end */"),
                _grab(source, "function readAloudSpeechText",
                      "\n}\n"),
            ]))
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
    ";return {parseRichBlocks, extractEntryLinks," +
    " readAloudSpeechText};")();
  const cases = {
    foot: "Text[^1] end\n\n[^1]: note text",
    footOrder: "bee[^b] aye[^a]\n\n[^a]: alpha\n[^b]: beta",
    footRepeat: "one[^x] two[^x]\n\n[^x]: shared",
    footLink: "Text[^1]\n\n[^1]: see [docs](https://example.com)",
    footCode: "Text[^1]\n\n[^1]: run `make test` now",
    footNoteSpoiler: "Text[^1]\n\n[^1]: ||hidden words|| shown",
    footInSpoiler: "||secret[^1]|| shown\n\n[^1]: the note",
    footUnused: "Text end\n\n[^1]: orphan note",
    footUndef: "fact[^missing] here",
    footCodeSpan: "`[^1]`\n\n[^1]: source note",
    footEscaped: "\\[^1] literal\n\n[^1]: source note",
    angle: "see <https://example.com/path> and " +
      "<bob@example.com> end",
    angleDest: "[docs](<https://example.com>) end",
    angleMailto: "mail <mailto:bob@example.com> end",
    bare: "see https://example.com/path end",
    under: "_em_ __strong__ ___both___ snake_case_name",
    headClose: "## Title ##\n\nbody",
    headTag: "## Title #tag\n\nbody",
    headCSharp: "## C# guide ##\n\nbody",
    setextHash: "Title ##\n===\n\nbody"
  };
  const o = {};
  Object.keys(cases).forEach(function (k) {
    o[k] = {
      blocks: f.parseRichBlocks(cases[k]),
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

        # Used footnotes speak as markers plus a
        # notes list, numbered by first reference
        # exactly as render numbers them; no raw
        # [^...] markdown is ever spoken for them.
        self.assertEqual(
            o["foot"]["speech"],
            "Text (footnote 1) end. Footnote 1: note text")
        self.assertEqual(
            o["footOrder"]["speech"],
            "bee (footnote 1) aye (footnote 2). "
            "Footnote 1: beta. Footnote 2: alpha")
        self.assertEqual(
            o["footRepeat"]["speech"],
            "one (footnote 1) two (footnote 1). "
            "Footnote 1: shared")
        for key in ("foot", "footOrder", "footRepeat",
                    "footLink", "footCode",
                    "footNoteSpoiler", "footInSpoiler"):
            self.assertNotIn("[^", o[key]["speech"], key)

        # Note contents go through the usual speech
        # passes: link label, code words, and a
        # spoiler inside a note stays hidden; a
        # marker inside a spoiler takes the hidden
        # words and its note with it.
        self.assertEqual(
            o["footLink"]["speech"],
            "Text (footnote 1). Footnote 1: see docs")
        self.assertEqual(
            o["footCode"]["speech"],
            "Text (footnote 1). "
            "Footnote 1: run make test now")
        self.assertIn("Spoiler hidden",
                      o["footNoteSpoiler"]["speech"])
        self.assertNotIn("hidden words",
                         o["footNoteSpoiler"]["speech"])
        self.assertIn("Spoiler hidden",
                      o["footInSpoiler"]["speech"])
        self.assertNotIn("secret",
                         o["footInSpoiler"]["speech"])
        self.assertNotIn("the note",
                         o["footInSpoiler"]["speech"])
        self.assertIn("Footnote 1: Spoiler hidden.",
                      o["footInSpoiler"]["speech"])

        # Unused, undefined, code-span and escaped
        # footnote forms are literal words in
        # render, so they stay literal in speech.
        self.assertIn("[^1]: orphan note",
                      o["footUnused"]["speech"])
        self.assertIn("[^missing]",
                      o["footUndef"]["speech"])
        self.assertIn("[^1]", o["footCodeSpan"]["speech"])
        self.assertIn("[^1] literal",
                      o["footEscaped"]["speech"])
        self.assertNotIn("\\", o["footEscaped"]["speech"])

        # Angle autolinks speak their address; an
        # angle destination still speaks its label,
        # and a bare address still speaks as a link.
        self.assertEqual(
            o["angle"]["speech"],
            "see example.com/path and bob@example.com end")
        self.assertEqual(o["angleDest"]["speech"],
                         "docs end")
        self.assertEqual(o["angleMailto"]["speech"],
                         "mail bob@example.com end")
        self.assertEqual(o["bare"]["speech"],
                         "see link end")

        # Underscore emphasis speaks its words;
        # snake_case is not emphasis anywhere.
        self.assertEqual(
            o["under"]["speech"],
            "em strong both snake_case_name")

        # ATX closing hashes never speak; a #tag,
        # a C# heading and setext hashes are words.
        self.assertEqual(o["headClose"]["speech"],
                         "Title. body")
        self.assertEqual(o["headTag"]["speech"],
                         "Title #tag. body")
        self.assertEqual(o["headCSharp"]["speech"],
                         "C# guide. body")
        self.assertEqual(o["setextHash"]["speech"],
                         "Title ##. body")


if __name__ == "__main__":
    unittest.main()
