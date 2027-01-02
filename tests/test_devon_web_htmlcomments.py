"""Devon web HTML comments.

Before: ``<!-- secret https://example.com/hidden -->``
rendered as visible words in both UIs, the address
inside was clickable and listed in the links panel,
a fence inside a comment rendered as a code block
and listed in the code panel, and a comment-only
paragraph split lists -- while read-aloud already
hid the same words.

After: closed HTML comments drop in render, panel
and code alike. Comments inside code spans and
fences stay exactly as sent, an escaped form
renders as literal comment words (the escape is
honoured, no backslash soup), unclosed forms stay
literal, and raw text is unmutated.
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
class HtmlCommentTests(unittest.TestCase):
    def test_html_comments_both_uis(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join([
                _grab(source, "/* code-render:start",
                      "/* code-render:end */"),
                _grab(source, "/* rich-render:start",
                      "/* rich-render:end */"),
                _grab(source, "/* links-panel:start",
                      "/* links-panel:end */"),
                _grab(source, "/* code-panel:start",
                      "/* code-panel:end */"),
                _grab(source, "function readAloudSpeechText",
                      "\n}\n"),
            ]))
        for name in ("code-render", "rich-render",
                     "links-panel", "code-panel"):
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
    ";return {parseRichInline, parseRichBlocks," +
    " parseCodeSegments, extractEntryLinks," +
    " extractEntryCode, readAloudSpeechText};")();
  function text(toks) {
    return toks.map(function (t) {
      return (t.text || "") +
        (t.children ? text(t.children) : "") +
        (t.alt ? "|" + t.alt : "") +
        (t.title ? "|" + t.title : "");
    }).join("");
  }
  const cases = {
    inline: "hello <!-- secret " +
      "https://example.com/hidden --> world",
    block: "before\n\n<!-- draft note\n" +
      "https://example.com/hidden -->\n\nafter",
    heading: "# Title <!-- note -->\n\nbody",
    list: "- one\n<!-- note -->\n- two",
    table: "| A |\n|---|\n| <!-- x|y -->cell |",
    label: "[<!-- x -->label]" +
      "(https://example.com) end",
    alt: "![<!-- x -->pic](https://example.com/i.png)",
    title: "[label](https://example.com " +
      "\"<!-- y -->cap\")",
    spoiler: "||<!-- hidden --> secret|| shown",
    codeSpan: "`<!-- keep -->` and <!-- drop --> done",
    fence: "```html\n<!-- keep -->\n```\n\n" +
      "after <!-- drop -->",
    fencedComment: "before\n\n<!--\n```python\n" +
      "secret()\n```\n-->\n\nafter",
    refInComment: "[x][r]\n\n<!-- [r]: " +
      "https://example.com/hidden -->",
    abrupt: "a <!--> b <!---> c <!----> d",
    escaped: "a \\<!-- literal --> b",
    unclosed: "hello <!-- never closed",
    speechGt: "hello <!-- a > b " +
      "https://example.com/hidden --> world",
    htmlCode: "a <code><!-- keep --></code> b",
  };
  const o = {};
  Object.keys(cases).forEach(function (k) {
    o[k] = {
      blocks: f.parseRichBlocks(cases[k]),
      inline: text(f.parseRichInline(cases[k])),
      segments: f.parseCodeSegments(cases[k]),
      panel: f.extractEntryLinks(cases[k])
        .map(function (l) {
          return l.href + "|" + l.label; }),
      code: f.extractEntryCode(cases[k]),
      speech: f.readAloudSpeechText(cases[k]),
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
        self.assertEqual(o["inline"]["inline"],
                         "hello  world")
        self.assertEqual(o["inline"]["panel"], [])
        self.assertEqual(o["inline"]["speech"],
                         "hello world")
        self.assertEqual(
            [b["type"] for b in o["block"]["blocks"]],
            ["paragraph", "paragraph"])
        self.assertEqual(o["block"]["panel"], [])
        self.assertEqual(o["heading"]["blocks"][0],
                         {"type": "heading", "level": 1,
                          "text": "Title",
                          "anchor": "title"})
        self.assertEqual(len(o["list"]["blocks"]), 1)
        self.assertEqual(
            [i["text"] for i in
             o["list"]["blocks"][0]["items"]],
            ["one", "two"])
        self.assertEqual(
            o["table"]["blocks"][0]["rows"], [["cell"]])
        self.assertEqual(o["label"]["inline"],
                         "label end")
        self.assertEqual(o["label"]["panel"],
                         ["https://example.com|label"])
        self.assertEqual(o["alt"]["inline"], "|pic")
        self.assertEqual(o["title"]["inline"],
                         "label|cap")
        self.assertNotIn("hidden",
                         o["spoiler"]["inline"])
        self.assertIn("secret", o["spoiler"]["inline"])
        self.assertEqual(o["codeSpan"]["inline"],
                         "<!-- keep --> and  done")
        self.assertEqual(
            o["fence"]["segments"][0],
            {"type": "code", "lang": "html",
             "code": "<!-- keep -->"})
        self.assertEqual(
            o["fence"]["code"],
            [{"lang": "html", "code": "<!-- keep -->"}])
        self.assertEqual(
            [s["type"] for s in
             o["fencedComment"]["segments"]],
            ["text"])
        self.assertEqual(o["fencedComment"]["code"], [])
        self.assertEqual(o["refInComment"]["panel"], [])
        self.assertNotIn("hidden",
                         o["refInComment"]["inline"])
        self.assertEqual(o["abrupt"]["inline"],
                         "a  b  c  d")
        self.assertEqual(o["escaped"]["inline"],
                         "a <!-- literal --> b")
        self.assertEqual(o["unclosed"]["inline"],
                         "hello <!-- never closed")
        self.assertEqual(o["speechGt"]["speech"],
                         "hello world")
        self.assertEqual(o["speechGt"]["panel"], [])
        self.assertEqual(o["htmlCode"]["inline"],
                         "a <!-- keep --> b")


if __name__ == "__main__":
    unittest.main()
