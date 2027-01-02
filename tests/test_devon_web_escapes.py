"""Devon web backslash escapes of punctuation.

Before: only a subset of escapes rendered literal
(\\*, \\_, \\`, \\[, \\], \\~, \\!, \\$, \\|, \\=, \\^,
\\:, \\\\); the rest -- \\#, \\>, \\-, \\+, \\., \\<,
\\&, \\( and friends, the forms Telegram-style and
model output is full of -- showed their backslashes
in both UIs, read-aloud spoke them, an escaped link
\\[x\\](url) became a maths token in render, listed
in the links panel and spoke as "(link)", an escaped
reference resolved anyway, and alt/title/label words
kept their backslashes in the panel and speech.

After: a backslash before ASCII punctuation is the
literal punctuation on every surface -- render,
links panel and read-aloud agree, an escaped link /
reference / autolink is literal words that never
list, and code spans, fences, regex forms (\\d, \\w)
and Windows paths keep their backslashes exactly.
Paired TeX delimiters \\(...\\) / \\[...\\] stay maths.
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
class EscapeTests(unittest.TestCase):
    def test_escapes_both_uis(self):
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
        for name in ("code-render", "code-panel",
                     "rich-render", "links-panel"):
            self.assertEqual(
                _grab(JS, "/* " + name + ":start",
                      "/* " + name + ":end */"),
                _grab(CONSOLE, "/* " + name + ":start",
                      "/* " + name + ":end */"),
                name + " block must be identical")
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
    ";return {parseRichBlocks, parseRichInline," +
    " extractEntryLinks, readAloudSpeechText};")();
  const cases = {
    punct: "\\# hash \\> quote \\- dash \\+ plus " +
      "\\. dot \\, comma \\? q \\/ slash \\@ at " +
      "\\% pct \\; semi \\' apos \\\" quot " +
      "\\{brace\\} \\(paren",
    marks: "\\*not italic\\* \\_x\\_ \\~\\~strike\\~\\~ " +
      "\\`code\\` \\|\\|spoiler\\|\\| \\=\\=mark\\=\\=",
    dollar: "Costs \\$5 and \\$10 total",
    escLink: "Type \\[not a link\\](https://example.com) literally",
    escLinkOpen: "Type \\[not a link](https://example.com) literally",
    escRef: "See \\[docs\\][d] here\n\n[d]: https://example.com",
    escAuto: "\\<https://example.com\\> and <https://example.org>",
    escBang: "\\!important and \\![alt](https://example.com/i.png)",
    escImage: "\\!\\[alt\\](https://example.com/i.png)",
    entity: "\\<tag\\> and \\&amp; stays",
    table: "| A | B |\n|---|---|\n| x \\| y | z |",
    codeSpan: "Use `\\*` in code and \\* outside",
    fence: "```\n\\# not a heading \\[x\\](https://example.com)\n```\n\n\\# real words",
    regex: "Pattern \\d+ and \\w+ and \\s here",
    winPath: "Open C:\\Users\\dev\\file.txt now",
    dblSlash: "Path C:\\\\Users and \\\\n literal",
    numList: "1\\. first\n2\\. second",
    heading: "## Title \\#tag \\*star\\*",
    altTitle: "![a \\* b](https://example.com/i.png \"t \\# u\")",
    label: "[a \\* b \\# c](https://example.com)",
    math: "\\[x + y\\] and \\(a + b\\) done",
    foot: "Text\\[^1] note\n\n[^1]: the note",
    bareEsc: "Visit example\\.com or bob\\@example.com today",
    real: "*real italic* [real](https://example.com) #tag"
  };
  const o = {};
  Object.keys(cases).forEach(function (k) {
    const t = cases[k];
    o[k] = {
      toks: f.parseRichInline(t),
      blocks: f.parseRichBlocks(t),
      links: f.extractEntryLinks(t),
      speech: f.readAloudSpeechText(t)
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

        def text(key):
            return "".join(
                t.get("text", "") for t in o[key]["toks"]
                if t["type"] == "text")

        # Every ASCII punctuation escape is literal
        # punctuation, no backslash soup, in render
        # and in speech.
        self.assertEqual(
            text("punct"),
            "# hash > quote - dash + plus . dot , comma "
            "? q / slash @ at % pct ; semi ' apos "
            "\" quot {brace} (paren")
        self.assertNotIn("\\", o["punct"]["speech"])
        self.assertEqual(
            text("marks"),
            "*not italic* _x_ ~~strike~~ `code` "
            "||spoiler|| ==mark==")
        self.assertNotIn("\\", o["marks"]["speech"])
        self.assertEqual(text("dollar"),
                         "Costs $5 and $10 total")
        self.assertEqual(o["dollar"]["speech"],
                         "Costs $5 and $10 total")

        # An escaped link is literal words: no maths
        # token, no link token, never lists, and
        # speech says the label words.
        for key in ("escLink", "escLinkOpen"):
            self.assertEqual(
                [t["type"] for t in o[key]["toks"]],
                ["text"], key)
            self.assertIn("[not a link]",
                          text(key), key)
            self.assertEqual(o[key]["links"], [], key)
            self.assertNotIn("\\", o[key]["speech"], key)
            self.assertNotIn("example.com",
                             o[key]["speech"], key)
        # The escaped reference never resolves; the
        # unused definition line stays visible words,
        # so its bare address lists exactly as the
        # rendered paragraph autolinks it.
        self.assertEqual(
            o["escRef"]["links"],
            [{"href": "https://example.com",
              "label": "https://example.com"}])
        self.assertNotIn("\\", o["escRef"]["speech"])
        self.assertIn("docs", o["escRef"]["speech"])

        # Escaped autolink is literal; the real one
        # still links and lists.
        self.assertEqual(
            [link["href"] for link in o["escAuto"]["links"]],
            ["https://example.org"])
        self.assertIn("<https://example.com>",
                      text("escAuto"))

        # Escaped bang: literal bang plus a real link
        # (not an image); escaped bang and bracket:
        # literal image words, nothing lists.
        self.assertIn("!important and !", text("escBang"))
        self.assertEqual(
            [link["href"] for link in o["escBang"]["links"]],
            ["https://example.com/i.png"])
        self.assertNotIn("Image:", o["escBang"]["speech"])
        self.assertEqual(o["escImage"]["links"], [])
        self.assertIn("![alt]", text("escImage"))

        # Escaped angle/entity stay literal words.
        self.assertEqual(text("entity"),
                         "<tag> and &amp; stays")

        # Table cell pipe, code span and fence keep
        # their exact contents; speech agrees.
        self.assertEqual(
            o["table"]["blocks"][0]["rows"],
            [["x | y", "z"]])
        self.assertNotIn("\\", o["table"]["speech"])
        code_toks = [t for t in o["codeSpan"]["toks"]
                     if t["type"] == "code"]
        self.assertEqual(code_toks[0]["text"], "\\*")
        self.assertEqual(o["fence"]["links"], [])
        self.assertNotIn("not a heading",
                         o["fence"]["speech"])
        self.assertIn("# real words",
                      o["fence"]["speech"])

        # Letter escapes are not markdown escapes:
        # regex forms and Windows paths keep theirs.
        self.assertEqual(
            text("regex"),
            "Pattern \\d+ and \\w+ and \\s here")
        self.assertIn("\\d+", o["regex"]["speech"])
        self.assertEqual(
            text("winPath"),
            "Open C:\\Users\\dev\\file.txt now")
        self.assertEqual(text("dblSlash"),
                         "Path C:\\Users and \\n literal")

        # Block forms: escaped number/heading words
        # render and speak without backslashes.
        self.assertNotIn("\\", o["numList"]["speech"])
        self.assertIn("1. first", o["numList"]["speech"])
        self.assertNotIn("\\", o["heading"]["speech"])

        # Alt, title and label words unescape on
        # every surface.
        img = [t for t in o["altTitle"]["toks"]
               if t["type"] == "image"][0]
        self.assertEqual(img["alt"], "a * b")
        self.assertEqual(
            o["altTitle"]["links"][0]["label"], "a * b")
        self.assertNotIn("\\", o["altTitle"]["speech"])
        self.assertEqual(
            o["label"]["links"][0]["label"], "a * b # c")
        self.assertNotIn("\\", o["label"]["speech"])

        # Paired TeX delimiters stay maths; an
        # escaped footnote marker stays literal;
        # escaped dot/at never autolink.
        self.assertEqual(
            [t["type"] for t in o["math"]["toks"]
             if t["type"] == "math"],
            ["math", "math"])
        self.assertEqual(o["foot"]["links"], [])
        self.assertNotIn("\\", o["foot"]["speech"])
        self.assertEqual(o["bareEsc"]["links"], [])
        self.assertEqual(
            text("bareEsc"),
            "Visit example.com or bob@example.com today")

        # Real markup still works.
        self.assertEqual(
            [link["href"] for link in o["real"]["links"]],
            ["https://example.com"])
        self.assertIn("real italic", o["real"]["speech"])


if __name__ == "__main__":
    unittest.main()
