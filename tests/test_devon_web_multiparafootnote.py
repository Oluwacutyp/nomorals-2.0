"""Devon web multi-paragraph footnote bodies.

Before: only an immediately-indented continuation
line joined a footnote. A second paragraph indented
under the definition -- the standard long-note shape
-- escaped the note entirely: it rendered as a stray
paragraph in the middle of the reply (indent and
all), read-aloud spoke it there instead of in the
note, a list or code block in the note stood in the
body, and a spoiler-hidden note's second paragraph
was shown, spoken and listed in the links panel,
defeating the spoiler.

After: blank-separated indented paragraphs, lists,
fenced/indented code and quoted continuations belong
to the note whole, in render, the links panel and
read-aloud alike. An unused definition stays literal
whole, an unindented paragraph after a note stays in
the body, and a spoiler-hidden note hides every
paragraph.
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
class MultiParaFootnoteTests(unittest.TestCase):
    def test_multipara_footnotes_both_uis(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join([
                _grab(source, "/* code-render:start",
                      "/* code-render:end */"),
                _grab(source, "/* rich-render:start",
                      "/* rich-render:end */"),
                _grab(source, "/* links-panel:start",
                      "/* links-panel:end */"),
                _grab(source, "function readAloudSpeechText",
                      "\n}\n"),
            ]))
        for name in ("code-render", "rich-render",
                     "links-panel"):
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
    "\nfunction stampParts() { return null; }" +
    ";return {parseRichBlocks, extractEntryLinks," +
    " readAloudSpeechText};")();
  const cases = {
    multi: "text[^1] end\n\n[^1]: first para\n\n" +
      "    second para [docs](https://example.com)" +
      " here\n\nafter",
    wrap: "text[^1]\n\n[^1]: first\n\n" +
      "    second line one\n    second line two\n\n" +
      "    third para",
    list: "text[^1]\n\n[^1]: intro\n\n" +
      "    - alpha\n    - beta\n\nafter",
    code: "text[^1]\n\n[^1]: intro\n\n" +
      "        code line\n\nafter",
    fence: "text[^1]\n\n[^1]: intro\n\n" +
      "    ```\n    code word\n    ```\n\nafter",
    quote: "> text[^1]\n>\n> [^1]: first\n>\n" +
      ">     second para",
    two: "a[^1] b[^2]\n\n[^1]: one first\n\n" +
      "    one second\n\n[^2]: two first\n\n" +
      "    two second",
    tab: "text[^1]\n\n[^1]: first\n\n" +
      "\tsecond para",
    spoiler: "||hidden[^1]|| end\n\n[^1]: first\n\n" +
      "    secret second [x](https://example.com/s)",
    unused: "hello\n\n[^1]: first\n\n" +
      "    second para",
    unindented: "text[^1]\n\n[^1]: first\n\n" +
      "body para",
    immediate: "fact[^1]\n\n[^1]: first line\n" +
      "    continued here",
    refInNote: "text[^1]\n\n[^1]: first\n\n" +
      "    see [docs][d]\n\n" +
      "[d]: https://example.com"
  };
  const o = {};
  Object.keys(cases).forEach(function (k) {
    const t = cases[k];
    const bs = f.parseRichBlocks(t);
    o[k] = {
      blocks: bs.map(function (b) {
        return {type: b.type, text: b.text || "",
          items: (b.items || []).map(function (it) {
            return {num: it.num || 0,
              text: it.text || "",
              hidden: !!it.hidden}; })}; }),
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
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1],
                         "both UIs must agree")
        o = results[0]

        def notes(key):
            return [it for b in o[key]["blocks"]
                    if b["type"] == "footnotes"
                    for it in b["items"]]

        def body(key):
            return " ".join(
                b["text"] for b in o[key]["blocks"]
                if b["type"] != "footnotes")

        # Second paragraph belongs to the note whole:
        # no stray indented paragraph in the body, the
        # panel lists its link, speech speaks it in
        # the note after the body.
        self.assertEqual(
            notes("multi"),
            [{"num": 1, "hidden": False,
              "text": "first para\n\nsecond para "
                      "[docs](https://example.com) here"}])
        self.assertNotIn("second para", body("multi"))
        self.assertEqual(o["multi"]["links"], [{
            "href": "https://example.com",
            "label": "docs"}])
        self.assertLess(
            o["multi"]["speech"].index("after"),
            o["multi"]["speech"].index("second para"))
        self.assertIn("Footnote 1: first para",
                      o["multi"]["speech"])
        # Wrapped lines join, third paragraph is its
        # own paragraph in the note.
        self.assertEqual(
            notes("wrap")[0]["text"],
            "first\n\nsecond line one second line two"
            "\n\nthird para")
        # List, indented code and fenced code in the
        # note stay in the note as blocks.
        self.assertEqual(
            notes("list")[0]["text"],
            "intro\n\n- alpha\n- beta")
        self.assertNotIn("alpha", body("list"))
        self.assertIn("alpha", o["list"]["speech"])
        self.assertEqual(
            notes("code")[0]["text"],
            "intro\n\n    code line")
        self.assertNotIn("code line", body("code"))
        self.assertNotIn("code line",
                         o["code"]["speech"])
        self.assertIn("Code block skipped",
                      o["code"]["speech"])
        self.assertEqual(
            notes("fence")[0]["text"],
            "intro\n\n```\ncode word\n```")
        self.assertNotIn("code word", body("fence"))
        self.assertNotIn("code word",
                         o["fence"]["speech"])
        # Quoted note: second paragraph joins, quote
        # body keeps only the reference sentence.
        self.assertEqual(
            notes("quote")[0]["text"],
            "first\n\nsecond para")
        self.assertNotIn("second para", body("quote"))
        # Each note keeps its own second paragraph.
        self.assertEqual(
            [n["text"] for n in notes("two")],
            ["one first\n\none second",
             "two first\n\ntwo second"])
        # Tab indent is a continuation too.
        self.assertEqual(
            notes("tab")[0]["text"],
            "first\n\nsecond para")
        # Spoiler-hidden note hides every paragraph:
        # nothing shown in the body, spoken, or listed.
        self.assertEqual(
            notes("spoiler"),
            [{"num": 1, "hidden": True,
              "text": "first\n\nsecret second "
                      "[x](https://example.com/s)"}])
        self.assertNotIn("secret", body("spoiler"))
        self.assertNotIn("secret",
                         o["spoiler"]["speech"])
        self.assertEqual(o["spoiler"]["links"], [])
        # Unused definition stays literal whole.
        self.assertEqual(notes("unused"), [])
        self.assertIn("[^1]: first", body("unused"))
        self.assertIn("second para", body("unused"))
        # Unindented paragraph after a note is body.
        self.assertEqual(
            notes("unindented")[0]["text"], "first")
        self.assertIn("body para", body("unindented"))
        # Immediate continuation still joins as before.
        self.assertEqual(
            notes("immediate")[0]["text"],
            "first line continued here")
        # A reference link in the second paragraph
        # resolves and lists under its label.
        self.assertIn("[docs](https://example.com)",
                      notes("refInNote")[0]["text"])
        self.assertEqual(o["refInNote"]["links"], [{
            "href": "https://example.com",
            "label": "docs"}])


if __name__ == "__main__":
    unittest.main()
