"""Devon web spoiler hard against a pipe.

Before: a spoiler whose closing pipes sat hard against
another pipe -- the natural table shape
``| ||secret|||x |`` with no space before the cell
separator, or prose ``||secret||| then`` -- was not a
spoiler at all in either UI. The row truncated to empty
cells (hidden words and every following cell lost), a
header-row spoiler killed the whole table, read-aloud
spoke the hidden words aloud, and a link inside listed
in the links panel under its label.

After: the closing ``||`` may be followed by a further
pipe, which stands as the separator/literal it is.
The cell and its neighbours survive, the spoiler
renders tap-to-reveal, speech says one is hidden, and
nothing inside lists. Spaced logical-or, empty and
unclosed forms stay literal, code spans stay code, and
raw text is unmutated.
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
class SpoilerHardPipeTests(unittest.TestCase):
    def test_spoiler_hard_against_pipe_both_uis(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join([
                _grab(source, "/* rich-render:start",
                      "/* rich-render:end */"),
                _grab(source, "/* links-panel:start",
                      "/* links-panel:end */"),
                _grab(source, "function readAloudSpeechText",
                      "\n}\n"),
            ]))
        self.assertEqual(
            _grab(JS, "/* rich-render:start",
                  "/* rich-render:end */"),
            _grab(CONSOLE, "/* rich-render:start",
                  "/* rich-render:end */"),
            "rich-render block must be identical")
        self.assertEqual(
            _grab(JS, "/* links-panel:start",
                  "/* links-panel:end */"),
            _grab(CONSOLE, "/* links-panel:start",
                  "/* links-panel:end */"),
            "links-panel block must be identical")
        script = r"""
const blocks = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    ";return {parseRichInline, parseRichBlocks," +
    " extractEntryLinks, readAloudSpeechText};")();
  const head = "| A | B |\n|---|---|\n";
  const linked = head +
    "| ||[docs](https://example.com/s)|||x |";
  return {
    cell: f.parseRichBlocks(head +
      "| ||secret|||x |"),
    header: f.parseRichBlocks(
      "| ||secret||| B |\n|---|---|\n| 1 | 2 |"),
    inline: f.parseRichInline("pick ||secret||| then"),
    adjacent: f.parseRichInline("||one||||two||"),
    logicalOr: f.parseRichInline("a || b || c"),
    empty: f.parseRichInline("|||| end"),
    unclosed: f.parseRichInline("||secret end"),
    codeSpan: f.parseRichInline("`||secret|||`"),
    panel: f.extractEntryLinks(linked),
    panelProse: f.extractEntryLinks(
      "pick ||[docs](https://example.com/s)||| then"),
    speech: f.readAloudSpeechText(head +
      "| ||secret|||x |"),
    speechProse: f.readAloudSpeechText(
      "pick ||secret||| then go"),
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        speech = [(r.pop("speech"), r.pop("speechProse"))
                  for r in results]
        self.assertEqual(results[0], results[1],
                         "both UIs must agree")
        r = results[0]
        # The hard-against-separator cell and the cell
        # after it survive whole.
        self.assertEqual(r["cell"], [{
            "type": "table", "header": ["A", "B"],
            "align": [None, None],
            "rows": [["||secret||", "x"]]}])
        self.assertEqual(r["header"], [{
            "type": "table",
            "header": ["||secret||", "B"],
            "align": [None, None],
            "rows": [["1", "2"]]}])
        # Prose: spoiler token, then the extra pipe
        # stands literal.
        self.assertEqual(r["inline"], [
            {"type": "text", "text": "pick "},
            {"type": "spoiler",
             "children": [{"type": "text",
                           "text": "secret"}]},
            {"type": "text", "text": "| then"}])
        self.assertEqual(
            [t["type"] for t in r["adjacent"]],
            ["spoiler", "spoiler"])
        # Non-spoiler forms stay literal.
        for key in ("logicalOr", "empty", "unclosed"):
            self.assertNotIn(
                "spoiler", json.dumps(r[key]), key)
        self.assertEqual(r["codeSpan"], [{
            "type": "code", "text": "||secret|||"}])
        # Nothing inside lists, in table or prose.
        self.assertEqual(r["panel"], [])
        self.assertEqual(r["panelProse"], [])
        # Nothing inside is spoken.
        for table_speech, prose_speech in speech:
            self.assertNotIn("secret", table_speech)
            self.assertIn("Spoiler hidden", table_speech)
            self.assertIn("x", table_speech)
            self.assertNotIn("secret", prose_speech)
            self.assertIn("Spoiler hidden", prose_speech)
