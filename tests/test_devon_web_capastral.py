"""Devon web remaining string-cap astral split.

Before: the search (200) and long-text
(20000) caps dropped a split surrogate
pair's high half, but every other string
cap kept it: attachment name/mime (200/
100), attachment_name (200), preview and
export body (500), live-arrival caption
(2000), code search (2000), tex (1000),
heading (300), description (160), label
(140/139/120), name (80). A name of 199
letters plus an emoji stored, synced and
rendered a lone surrogate no encoder
accepts cleanly.

After: every remaining string cap drops
the split high surrogate; a whole emoji
inside the cap stands. List caps (10/12/
20/50) and date slices are untouched.
Landed not live.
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
EMOJI = "\U0001F600"
NAME_SPLIT = "a" * 199 + EMOJI + "tail"
NAME_WHOLE = "b" * 198 + EMOJI
BODY_SPLIT = "c" * 499 + EMOJI + "tail"
STRING_CAPS = (80, 100, 120, 139, 140, 160,
               200, 300, 500, 1000, 2000)


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class CapAstralTests(unittest.TestCase):
    def _run(self, script, blocks):
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        return json.loads(result.stdout)

    def test_name_and_preview_caps(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join(
                _extract(source, m) for m in (
                    "pins", "transcript-export",
                    "import-preview")))
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const nameSplit = %s, nameWhole = %s,
  bodySplit = %s;
const out = blocks.map(function (block) {
  const p = new Function(block +
    "; return {pin: cleanPin," +
    " label: importPreviewLabel};")();
  const pin = function (name) {
    return p.pin({id: "t-1", role: "you",
      text: "hi", attachment_name: name,
      attachment_kind: "file"});
  };
  return {
    pinSplit: pin(nameSplit).attachment_name,
    pinWhole: pin(nameWhole).attachment_name,
    bodySplit: p.label({role: "you",
      text: bodySplit})
  };
});
console.log(JSON.stringify(out));
""" % (json.dumps(NAME_SPLIT),
       json.dumps(NAME_WHOLE),
       json.dumps(BODY_SPLIT))
        for ui in self._run(script, blocks):
            self.assertEqual(ui["pinSplit"],
                             "a" * 199)
            self.assertEqual(ui["pinWhole"],
                             NAME_WHOLE)
            self.assertEqual(ui["bodySplit"],
                             "You: " + "c" * 499)

    def test_no_unguarded_string_cap_remains(self):
        pattern = re.compile(
            r"slice\(0, ?(%s)\)(?!\.replace|;return)"
            % "|".join(str(c)
                       for c in STRING_CAPS))
        for source in (JS, CONSOLE):
            for line in source.splitlines():
                if re.search(
                        r"\b(?:out|hits)\.slice", line):
                    continue  # list cap, not words
                self.assertIsNone(
                    pattern.search(line), line)


if __name__ == "__main__":
    unittest.main()
