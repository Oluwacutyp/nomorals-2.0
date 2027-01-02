"""Devon web table cells keep inline constructs whole.

Before: a pipe inside a construct in a table cell
split the row on that pipe, so "[Title | Site](url)"
rendered as a truncated "[Title" cell, the following
cell shifted and the last cell was lost; a link pipe
in the header killed the whole table; maths absolute
value "$|x| + |y|$" destroyed its row. Code spans
and spoilers were already atomic; links, images,
emphasis, maths and inline HTML were not. The links
panel already knew the whole label, so eye and panel
disagreed.

After: splitTableRow treats a construct the inline
token accepts (link, image, linked image, emphasis
family, maths, safe inline HTML, angle autolink,
escaped construct, abbreviation sentinel) as one
atomic unit, like a code span or spoiler. Plain
pipes, plain brackets, unsafe destinations,
unclosed forms and multiplication still split as
cell separators, and raw text is unmutated.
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
class TablePipeTests(unittest.TestCase):
    def test_construct_pipe_survives_both_uis(self):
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
        script = r"""
const blocks = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    ";return {parseRichInline, parseRichBlocks," +
    " extractEntryLinks, readAloudSpeechText};")();
  function T(row) {
    return "| Name | Note |\n|---|---|\n| " +
      row + " | tail |";
  }
  const cases = {
    link: T("[Title | Site](https://example.com)"),
    linkTitle: T('[docs](https://example.com "a | b")'),
    linkDest: T("[docs](https://example.com/a|b)"),
    linkAnchor: T("[a | b](#setup)"),
    img: T("![chart | 2026]" +
      "(https://example.com/i.png)"),
    linked: T("[![a|b](https://example.com/i.png)]" +
      "(https://example.com)"),
    ref: "| Name | Note |\n|---|---|\n" +
      "| [a|b][d] | tail |\n\n[d]: https://example.com",
    header: "| [A | B](https://example.com) | Note |\n" +
      "|---|---|\n| x | y |",
    emph: T("*a | b* words"),
    strong: T("**a | b** words"),
    strike: T("~~a | b~~ words"),
    mark: T("==a | b== words"),
    math: T("$|x| + |y|$ done"),
    mathDisp: T("$$|x|$$ done"),
    htmlLink: T('<a href="https://example.com">' +
      "a | b</a>"),
    htmlImg: T('<img src="https://example.com/i.png"' +
      ' alt="a | b">'),
    htmlStrong: T("<strong>a | b</strong> words"),
    htmlCode: T("<code>a|b</code> words"),
    angle: T("<https://example.com/a|b> end"),
    escaped: T("\\[a|b\\](https://example.com)"),
    abbr: "| Name | Note |\n|---|---|\n" +
      "| HTML | tail |\n\n*[HTML]: Hyper | Text",
    spoiler: T("||hidden | words|| shown"),
    code: T("`a|b` code"),
    plain: T("a | b"),
    bracket: T("[not a link | words] here"),
    unsafe: T("[a|b](notaurl) here"),
    unclosedEmph: T("*a | b words"),
    multiply: "| A | B |\n|---|---|\n" +
      "| 2*3 | 4*5 |",
    currency: "| A | B |\n|---|---|\n" +
      "| $5 | $10 |",
    logicalOr: T("a || b")
  };
  const o = {};
  Object.keys(cases).forEach(function (k) {
    const b = f.parseRichBlocks(cases[k]);
    o[k] = {
      blocks: b,
      cell: b[0] && b[0].rows
        ? f.parseRichInline(b[0].rows[0][0]) : null,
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

        def rows(key):
            return o[key]["blocks"][0]["rows"]

        def find(key, kind):
            found = []

            def walk(toks):
                for tok in toks or []:
                    if tok.get("type") == kind:
                        found.append(tok)
                    walk(tok.get("children") or [])

            walk(o[key]["cell"])
            return found

        # A pipe inside a construct is words, never a
        # separator: the cell survives whole and the
        # following cell is not shifted or lost.
        whole = {
            "link": "[Title | Site](https://example.com)",
            "linkTitle":
                '[docs](https://example.com "a | b")',
            "linkDest": "[docs](https://example.com/a|b)",
            "linkAnchor": "[a | b](#setup)",
            "img": "![chart | 2026]"
                   "(https://example.com/i.png)",
            "linked": "[![a|b]"
                      "(https://example.com/i.png)]"
                      "(https://example.com)",
            "ref": "[a|b](https://example.com)",
            "emph": "*a | b* words",
            "strong": "**a | b** words",
            "strike": "~~a | b~~ words",
            "mark": "==a | b== words",
            "math": "$|x| + |y|$ done",
            "mathDisp": "$$|x|$$ done",
            "htmlLink":
                '<a href="https://example.com">a | b</a>',
            "htmlImg": '<img src="https://example.com/i.png"'
                       ' alt="a | b">',
            "htmlStrong": "<strong>a | b</strong> words",
            "htmlCode": "<code>a|b</code> words",
            "angle": "<https://example.com/a|b> end",
            "escaped": "\\[a|b\\](https://example.com)",
            "spoiler": "||hidden | words|| shown",
            "code": "`a|b` code",
        }
        for key, cell in whole.items():
            self.assertEqual(rows(key), [[cell, "tail"]],
                             key)
            self.assertIn("tail", o[key]["speech"], key)

        # The header construct keeps the table a table.
        head = o["header"]["blocks"][0]
        self.assertEqual(head["type"], "table")
        self.assertEqual(
            head["header"],
            ["[A | B](https://example.com)", "Note"])
        self.assertEqual(head["rows"], [["x", "y"]])

        # The surviving cell renders as the construct,
        # and the panel label agrees with the eye.
        links = find("link", "link")
        self.assertEqual(len(links), 1)
        self.assertEqual(
            o["link"]["links"],
            [{"href": "https://example.com",
              "label": "Title | Site"}])
        self.assertEqual(len(find("img", "image")), 1)
        self.assertEqual(
            len(find("linked", "linked-image")), 1)
        self.assertEqual(len(find("emph", "em")), 1)
        self.assertEqual(len(find("strong", "strong")), 1)
        self.assertEqual(len(find("math", "math")), 1)
        self.assertEqual(
            len(find("htmlStrong", "strong")), 1)
        self.assertEqual(o["escaped"]["links"], [])
        self.assertEqual(find("escaped", "link"), [])

        # An abbreviation expansion holding a pipe
        # stays one cell (sentinel span is atomic).
        self.assertEqual(rows("abbr")[0][1], "tail")
        self.assertIn("HTML", rows("abbr")[0][0])

        # Plain pipes still separate cells: plain
        # words, a plain bracket, an unsafe
        # destination, an unclosed emphasis,
        # multiplication, currency and spaced
        # logical-or all split exactly as before.
        self.assertEqual(rows("plain"), [["a", "b"]])
        self.assertEqual(
            rows("bracket"),
            [["[not a link", "words] here"]])
        self.assertEqual(
            rows("unsafe"), [["[a", "b](notaurl) here"]])
        self.assertEqual(
            rows("unclosedEmph"), [["*a", "b words"]])
        self.assertEqual(
            rows("multiply"), [["2*3", "4*5"]])
        self.assertEqual(
            rows("currency"), [["$5", "$10"]])
        self.assertEqual(rows("logicalOr"), [["a", ""]])


if __name__ == "__main__":
    unittest.main()
