"""Devon web nested spoilers.

Before: ``||outer ||inner|| end||`` was not one spoiler
in either UI. Only the inner pair hid; the outer words
and the closing pipes stood in plain sight, read-aloud
spoke every hidden word, a link inside listed in the
links panel, and in a table the row truncated to empty
cells. The one form whose point is hiding leaked.

After: spoilers balance. A nested opener (after a space
or opening bracket) raises the depth and its close
lowers it, so the whole outer spoiler hides until tap,
revealing shows the inner spoiler still hidden, speech
says one is hidden, nothing inside lists, and table
cells and neighbours survive. Code spans and escaped
pipes inside never count as spoiler pipes. Spaced
logical-or, empty and unclosed forms stay literal.
Raw text is unmutated.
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
class NestedSpoilerTests(unittest.TestCase):
    def test_nested_spoiler_both_uis(self):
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
        for name in ("rich-render", "links-panel"):
            self.assertEqual(
                _grab(JS, "/* " + name + ":start",
                      "/* " + name + ":end */"),
                _grab(CONSOLE, "/* " + name + ":start",
                      "/* " + name + ":end */"),
                name + " block must be identical")
        self.assertEqual(
            _grab(JS, "function readAloudSpeechText", "\n}\n"),
            _grab(CONSOLE, "function readAloudSpeechText",
                  "\n}\n"),
            "speech function must be identical")
        script = r"""
const blocks = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    ";return {parseRichInline, parseRichBlocks," +
    " extractEntryLinks, readAloudSpeechText};")();
  const nested = "||outer ||inner|| end|| after";
  const linked = "||outer [docs](https://example.com/s)" +
    " ||inner|| end|| and [open](https://open.example)";
  const head = "| A | B |\n|---|---|\n";
  return {
    nested: f.parseRichInline(nested),
    deep: f.parseRichInline(
      "||a ||b ||c|| d|| e|| tail"),
    codeInside: f.parseRichInline(
      "||see `x||y` end|| after"),
    escapedInside: f.parseRichInline(
      "||a \\|\\| b|| after"),
    unclosedOuter: f.parseRichInline(
      "||outer ||inner|| end"),
    logicalOr: f.parseRichInline("a || b || c"),
    empty: f.parseRichInline("a |||| b"),
    table: f.parseRichBlocks(head +
      "| ||outer ||inner|| end|| | x |"),
    panel: f.extractEntryLinks(linked),
    speech: f.readAloudSpeechText(nested),
    speechLinked: f.readAloudSpeechText(linked),
    speechTable: f.readAloudSpeechText(head +
      "| ||outer ||inner|| end|| | x |")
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
        self.assertEqual(results[0], results[1],
                         "both UIs must agree")
        r = results[0]

        def texts(tokens):
            out = []
            for tok in tokens:
                if tok.get("text"):
                    out.append(tok["text"])
                out.extend(texts(tok.get("children", [])))
            return out

        # One outer spoiler; inner still a spoiler inside.
        self.assertEqual(
            [t["type"] for t in r["nested"]],
            ["spoiler", "text"])
        self.assertEqual(r["nested"][1]["text"], " after")
        inner_types = [t["type"]
                       for t in r["nested"][0]["children"]]
        self.assertIn("spoiler", inner_types)
        self.assertEqual(
            texts(r["nested"]),
            ["outer ", "inner", " end", " after"])
        # Depth three balances to one outer spoiler.
        self.assertEqual(
            [t["type"] for t in r["deep"]],
            ["spoiler", "text"])
        self.assertEqual(
            texts(r["deep"]),
            ["a ", "b ", "c", " d", " e", " tail"])
        # Pipes in a code span / escaped never count.
        self.assertEqual(
            [t["type"] for t in r["codeInside"]],
            ["spoiler", "text"])
        self.assertIn("code", [
            t["type"]
            for t in r["codeInside"][0]["children"]])
        self.assertEqual(
            [t["type"] for t in r["escapedInside"]],
            ["spoiler", "text"])
        # Unclosed outer degrades: inner hides, rest literal.
        self.assertIn("spoiler", [
            t["type"] for t in r["unclosedOuter"]])
        self.assertIn("outer", " ".join(
            texts(r["unclosedOuter"])))
        # Logical-or and empty stay literal words.
        self.assertNotIn("spoiler", [
            t["type"] for t in r["logicalOr"]])
        self.assertNotIn("spoiler", [
            t["type"] for t in r["empty"]])
        # Table cell and neighbour survive whole.
        self.assertEqual(r["table"][0]["type"], "table")
        self.assertEqual(
            r["table"][0]["rows"],
            [["||outer ||inner|| end||", "x"]])
        # Panel lists only the open link; speech hides all.
        self.assertEqual(
            [link["href"] for link in r["panel"]],
            ["https://open.example"])
        for spoken in (r["speech"], r["speechLinked"],
                       r["speechTable"]):
            self.assertIn("Spoiler hidden", spoken)
            for hidden in ("outer", "inner", "end", "docs"):
                self.assertNotIn(hidden, spoken)
        self.assertIn("after", r["speech"])


if __name__ == "__main__":
    unittest.main()
