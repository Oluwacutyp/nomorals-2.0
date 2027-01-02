"""Devon web nested spoiler hard against a word.

Before: ``||outer||inner secret|| end||`` (and the
colon form ``||note:||inner secret|| end||``) closed
the outer spoiler at the inner opener, because that
opener is hard against a word, not after a space.
The inner words stood in plain sight, read-aloud
spoke them, a link inside listed in the links panel,
and a table row truncated to empty cells.

After: a pipe pair hard against a word or colon may
open a nested spoiler when the pairs balance to a
close; revealing the outer still hides the inner.
When they cannot balance, the old close-first parse
stands, so adjacent spoilers, two spoilers joined
by a word, spaced logical-or, empty and unclosed
forms are unchanged. Raw text is unmutated.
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
class SpoilerHardNestTests(unittest.TestCase):
    def test_hard_nested_spoiler_both_uis(self):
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
  const word = "||outer||inner secret|| end|| after";
  const colon = "||note:||inner secret|| end|| after";
  const linked = "||outer||see " +
    "https://example.com/hidden|| end|| after";
  const table = "| A | B |\n|---|---|\n" +
    "| ||outer||inner|| end|| | x |";
  const hardPipe = "| A | B |\n|---|---|\n" +
    "| ||outer||inner|| end|||x |";
  return {
    word: f.parseRichInline(word),
    colon: f.parseRichInline(colon),
    deep: f.parseRichInline(
      "||a||b||c|| d|| e|| tail"),
    table: f.parseRichBlocks(table),
    hardPipe: f.parseRichBlocks(hardPipe),
    adjacent: f.parseRichInline("||one||||two|| after"),
    joined: f.parseRichInline(
      "||one||and||two|| after"),
    single: f.parseRichInline("||one||two|| after"),
    logicalOr: f.parseRichInline("a || b || c"),
    empty: f.parseRichInline("a |||| b"),
    unclosed: f.parseRichInline(
      "||outer||inner|| end"),
    codeSpan: f.parseRichInline(
      "||see `x||y` end|| after"),
    panel: f.extractEntryLinks(linked),
    speech: f.readAloudSpeechText(word),
    speechColon: f.readAloudSpeechText(colon),
    speechTable: f.readAloudSpeechText(table)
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

        # One outer spoiler; reveal shows outer words
        # and a still-hidden inner spoiler, then tail.
        for key, head in (("word", "outer"),
                          ("colon", "note:")):
            toks = r[key]
            self.assertEqual(
                [t["type"] for t in toks],
                ["spoiler", "text"], key)
            self.assertEqual(toks[1]["text"], " after")
            kids = toks[0]["children"]
            self.assertEqual(
                [t["type"] for t in kids],
                ["text", "spoiler", "text"], key)
            self.assertEqual(kids[0]["text"], head)
            self.assertEqual(
                texts(kids[1]["children"]),
                ["inner secret"])
            self.assertEqual(kids[2]["text"], " end")
        # Depth two hard against words balances too.
        self.assertEqual(r["deep"][0]["type"], "spoiler")
        self.assertEqual(r["deep"][1]["text"], " tail")
        self.assertIn("spoiler", [
            t["type"]
            for t in r["deep"][0]["children"]])
        # Table cell and hard-pipe separator survive.
        self.assertEqual(
            r["table"][0]["rows"],
            [["||outer||inner|| end||", "x"]])
        self.assertEqual(
            r["hardPipe"][0]["rows"],
            [["||outer||inner|| end||", "x"]])
        # Unbalanced hard pairs keep the old parse:
        # adjacent and word-joined spoilers stay two,
        # a lone trailing pair stays literal text.
        self.assertEqual(
            [t["type"] for t in r["adjacent"]],
            ["spoiler", "spoiler", "text"])
        self.assertEqual(
            [t["type"] for t in r["joined"]],
            ["spoiler", "text", "spoiler", "text"])
        self.assertEqual(
            texts(r["joined"]),
            ["one", "and", "two", " after"])
        self.assertEqual(
            [t["type"] for t in r["single"]],
            ["spoiler", "text"])
        self.assertEqual(
            texts(r["single"]),
            ["one", "two|| after"])
        # Logical-or, empty, unclosed stay literal;
        # pipes in a code span never count.
        for key in ("logicalOr", "empty"):
            self.assertNotIn("spoiler", [
                t["type"] for t in r[key]], key)
        # No balancing close: old close-first parse.
        self.assertEqual(
            [t["type"] for t in r["unclosed"]],
            ["spoiler", "text"])
        self.assertEqual(
            texts(r["unclosed"]),
            ["outer", "inner|| end"])
        self.assertEqual(
            r["codeSpan"][0]["type"], "spoiler")
        # Panel lists nothing hidden; speech hides
        # every nested word.
        self.assertEqual(r["panel"], [])
        for key in ("speech", "speechColon",
                    "speechTable"):
            self.assertNotIn("inner", r[key], key)
            self.assertNotIn("secret", r[key], key)
            self.assertIn("Spoiler hidden", r[key], key)
        self.assertIn("after", r["speech"])


if __name__ == "__main__":
    unittest.main()
