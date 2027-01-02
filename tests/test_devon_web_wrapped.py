"""Devon web inline constructs wrapped over a line.

Before: a link label, image alt, single emphasis,
code span or maths wrapped over a soft line break
-- the way models wrap long replies -- rendered as
markdown soup: "[docs\\nmore](url)" showed literal
brackets plus an autolinked destination, listed in
the links panel under the bare address and spoke
"[docs. more](link)"; "*em\\nmore*" kept its markers;
a code span kept its backticks.

After: a construct may wrap over one line break
(never a blank line, so paragraphs never fuse) in
render, the links panel and read-aloud alike, while
unclosed forms, currency and blank-line spans stay
literal words.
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
class WrappedTests(unittest.TestCase):
    def test_wrapped_constructs_both_uis(self):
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
    link: "[docs\nmore](https://example.com) end",
    linkHard: "[docs\\\nmore](https://example.com) end",
    linkCode: "[`code\nspan` docs]" +
      "(https://example.com) end",
    img: "![a\nb](https://example.com/i.png) end",
    linked: "[![alt\nmore]" +
      "(https://example.com/i.png)]" +
      "(https://example.com) end",
    emph: "*em start\nem end* plain",
    emphU: "_em\nmore_ end",
    emphStrong: "*em **bold\nmore** end* plain",
    code: "`code start\ncode end` plain",
    codeUrl: "`https://example.com\nmore` end",
    math: "$x +\ny$ done",
    mathDisp: "$$x +\ny$$ done",
    mathParen: "\\(x +\ny\\) done",
    quote: "> [docs\n> more](https://example.com)",
    spoiler: "||[docs\nmore]" +
      "(https://example.com)|| shown",
    blankLink: "[docs\n\nmore](https://example.com)",
    blankEmph: "*em\n\nmore* end",
    blankCode: "`code\n\nmore` end",
    blankMath: "$x\n\ny$ done",
    currency: "cost $5 and\n$10 total",
    unclosedLink: "[docs\nmore end",
    unclosedEmph: "*em\nmore end",
    escaped: "\\[docs\nmore\\](https://example.com)",
    escapedImg: "\\!\\[alt\nmore\\]" +
      "(https://example.com/i.png)"
  };
  const o = {};
  Object.keys(cases).forEach(function (k) {
    o[k] = {
      inline: f.parseRichInline(cases[k]),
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

        def find(key, kind):
            found = []

            def walk(toks):
                for tok in toks:
                    if tok.get("type") == kind:
                        found.append(tok)
                    walk(tok.get("children") or [])

            walk(o[key]["inline"])
            return found

        def tok_text(tok):
            parts = [tok.get("text") or ""]
            for child in tok.get("children") or []:
                parts.append(tok_text(child))
            return "".join(parts)

        # A wrapped label is one link, listed and
        # spoken under its words, never the address.
        for key in ("link", "linkHard"):
            links = find(key, "link")
            self.assertEqual(len(links), 1, key)
            self.assertEqual(
                links[0]["href"], "https://example.com")
            self.assertEqual(
                tok_text(links[0]).replace("\n", " "),
                "docs more")
            self.assertEqual(
                o[key]["links"],
                [{"href": "https://example.com",
                  "label": "docs more"}], key)
            self.assertEqual(o[key]["speech"],
                             "docs more end", key)
        self.assertEqual(len(find("linkCode", "link")), 1)
        self.assertEqual(len(find("linkCode", "code")), 1)

        # Wrapped alt text names the image in render,
        # panel and speech; a linked image wraps too.
        imgs = find("img", "image")
        self.assertEqual(len(imgs), 1)
        self.assertEqual(
            imgs[0]["alt"].replace("\n", " "), "a b")
        self.assertEqual(o["img"]["speech"],
                         "Image: a b. end")
        self.assertEqual(o["img"]["links"][0]["label"],
                         "a b")
        linked = find("linked", "linked-image")
        self.assertEqual(len(linked), 1)
        self.assertEqual(o["linked"]["speech"],
                         "Image: alt more. end")
        self.assertEqual(
            o["linked"]["links"],
            [{"href": "https://example.com",
              "label": "alt more"}])

        # Single emphasis wraps like strong already
        # did, including a strong nested inside it.
        for key, words in (("emph", "em start\nem end"),
                           ("emphU", "em\nmore")):
            ems = find(key, "em")
            self.assertEqual(len(ems), 1, key)
            self.assertEqual(tok_text(ems[0]), words)
            self.assertNotIn("*", o[key]["speech"])
            self.assertNotIn("_", o[key]["speech"])
        self.assertEqual(len(find("emphStrong", "em")), 1)
        self.assertEqual(
            len(find("emphStrong", "strong")), 1)

        # A wrapped code span is code, its line break
        # one space (CommonMark), and a destination
        # inside it never lists or speaks as a link.
        codes = find("code", "code")
        self.assertEqual(len(codes), 1)
        self.assertEqual(codes[0]["text"],
                         "code start code end")
        self.assertEqual(o["code"]["speech"],
                         "code start code end plain")
        self.assertEqual(len(find("codeUrl", "code")), 1)
        self.assertEqual(o["codeUrl"]["links"], [])

        # Wrapped maths renders as maths.
        for key in ("math", "mathDisp", "mathParen"):
            self.assertEqual(
                len(find(key, "math")), 1, key)

        # Containers and spoilers agree: the quote
        # link renders, the spoiler link stays hidden
        # from panel and speech until revealed.
        quote_text = o["quote"]["blocks"][0]["text"]
        self.assertIn("[docs", quote_text)
        self.assertEqual(o["spoiler"]["links"], [])
        self.assertNotIn("docs", o["spoiler"]["speech"])
        self.assertIn("Spoiler hidden",
                      o["spoiler"]["speech"])

        # A blank line never fuses paragraphs into a
        # construct; currency and unclosed or escaped
        # forms stay literal, nothing links.
        # The label never links across a blank line;
        # only the bare destination autolinks alone.
        for tok in find("blankLink", "link"):
            self.assertEqual(tok_text(tok), tok["href"])
        self.assertEqual(
            len(o["blankLink"]["blocks"]), 2)
        self.assertEqual(find("blankEmph", "em"), [])
        self.assertEqual(find("blankCode", "code"), [])
        self.assertEqual(find("blankMath", "math"), [])
        self.assertEqual(find("currency", "math"), [])
        self.assertEqual(find("unclosedLink", "link"), [])
        self.assertEqual(find("unclosedEmph", "em"), [])
        self.assertEqual(find("escaped", "link"), [])
        self.assertEqual(o["escaped"]["links"], [])
        self.assertEqual(o["escaped"]["speech"],
                         "docs more")
        self.assertEqual(find("escapedImg", "link"), [])
        self.assertEqual(find("escapedImg", "image"), [])
        self.assertEqual(o["escapedImg"]["links"], [])
        self.assertEqual(o["escapedImg"]["speech"],
                         "Image: alt more.")


if __name__ == "__main__":
    unittest.main()
