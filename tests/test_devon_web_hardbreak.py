"""Devon web hard line breaks (backslash-newline).

Before: a trailing backslash -- the CommonMark hard
break models emit for addresses, verse and stacked
lines -- showed its backslash in render ("Line one\\"
at the line end) in paragraphs, lists, quotes,
alerts, definition lists and spoilers, joined
footnote notes and details summaries kept it
("note one\\ note two"), and read-aloud spoke it
("Line one\\. Line two").

After: the backslash is the break, never a word --
render keeps the line break with no backslash,
speech pauses at the break, and an escaped
backslash before the newline, a Windows path, a
regex form and code keep theirs exactly.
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
class HardBreakTests(unittest.TestCase):
    def test_hard_break_both_uis(self):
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
        script = r"""
const blocks = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    "\nfunction stampParts() { return null; }" +
    ";return {parseRichBlocks, parseRichInline," +
    " extractEntryLinks, readAloudSpeechText};")();
  const cases = {
    para: "Line one\\\nLine two",
    crlf: "one\\\r\ntwo",
    list: "- item one\\\n  continued\n- item two",
    quote: "> quoted\\\n> next line",
    alert: "> [!NOTE]\n> note one\\\n> note two",
    deflist: "Term\n: def one\\\n  def two",
    spoiler: "||hidden\\\nwords|| shown",
    footNote: "Text[^1]\n\n[^1]: note one\\\n" +
      "    note two",
    details: "<details><summary>Head\\\nmore" +
      "</summary>body\\\nnext</details>",
    escBackslash: "one\\\\\ntwo",
    triple: "one\\\\\\\ntwo",
    winPath: "path C:\\Users\\name\\\nnext line",
    regex: "pattern \\d+\\\nnext",
    codeSpan: "`a\\b` and `x\\\ny` after",
    endSlash: "trailing\\",
    twoSpace: "Line one  \nLine two"
  };
  function tokText(toks) {
    return toks.map(function (t) {
      return (t.text || "") +
        tokText(t.children || []);
    }).join("");
  }
  function rendered(blocks) {
    return blocks.map(function (b) {
      var parts = [];
      if (b.text) parts.push(tokText(
        f.parseRichInline(b.text)));
      if (b.summary) parts.push(tokText(
        f.parseRichInline(b.summary)));
      (b.items || []).forEach(function (it) {
        if (it.text) parts.push(tokText(
          f.parseRichInline(it.text)));
        (it.terms || []).concat(it.defs || [])
          .forEach(function (t) {
            parts.push(tokText(
              f.parseRichInline(t)));
          });
      });
      (b.header || []).concat(
        ...(b.rows || [])).forEach(function (c) {
        parts.push(tokText(f.parseRichInline(c)));
      });
      return parts.join("\n");
    }).join("\n");
  }
  const o = {};
  Object.keys(cases).forEach(function (k) {
    const bl = f.parseRichBlocks(cases[k]);
    o[k] = {
      inline: f.parseRichInline(cases[k]),
      blocks: bl,
      rendered: rendered(bl),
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

        def inline_text(key):
            parts = []

            def walk(toks):
                for tok in toks:
                    if tok.get("text"):
                        parts.append(tok["text"])
                    walk(tok.get("children") or [])

            walk(o[key]["inline"])
            return "".join(parts)

        # The break renders as a break, no backslash
        # word at the line end, in every container.
        self.assertEqual(inline_text("para"),
                         "Line one\nLine two")
        self.assertEqual(inline_text("crlf"),
                         "one\ntwo")
        self.assertEqual(o["para"]["speech"],
                         "Line one. Line two")
        self.assertEqual(o["crlf"]["speech"],
                         "one. two")
        for key in ("list", "quote", "alert",
                    "deflist", "spoiler"):
            self.assertNotIn(
                "\\", o[key]["rendered"], key)
            self.assertNotIn("\\", o[key]["speech"],
                             key)
        self.assertIn("Spoiler hidden",
                      o["spoiler"]["speech"])
        self.assertNotIn("words", o["spoiler"]["speech"])

        # Joined surfaces drop the break marker too:
        # footnote note and details summary/body.
        notes = [b for b in o["footNote"]["blocks"]
                 if b["type"] == "footnotes"]
        self.assertEqual(notes[0]["items"][0]["text"],
                         "note one note two")
        self.assertEqual(
            o["footNote"]["speech"],
            "Text (footnote 1). "
            "Footnote 1: note one note two")
        det = o["details"]["blocks"][0]
        self.assertEqual(det["summary"], "Head more")
        self.assertNotIn("\\", o["details"]["speech"])

        # An escaped backslash before the newline is
        # a literal backslash, then the break; three
        # are a literal plus a hard break. Paths and
        # regex forms keep theirs, code keeps its
        # own, a trailing backslash with no newline
        # stays, and the two-space break is untouched.
        self.assertEqual(inline_text("escBackslash"),
                         "one\\\ntwo")
        self.assertEqual(inline_text("triple"),
                         "one\\\ntwo")
        self.assertIn("C:\\Users\\name\nnext line",
                      inline_text("winPath"))
        self.assertIn("\\d+\nnext",
                      inline_text("regex"))
        self.assertIn("a\\b", inline_text("codeSpan"))
        self.assertEqual(inline_text("endSlash"),
                         "trailing\\")
        self.assertEqual(o["twoSpace"]["speech"],
                         "Line one. Line two")



if __name__ == "__main__":
    unittest.main()
