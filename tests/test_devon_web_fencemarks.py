"""Devon web fence markers: tilde + longer-run fences.

Before: only backtick fences split out as code. A tilde
fence (~~~python) rendered as literal tildes in a plain
bubble with no language label, copy button or code-panel
snippet, read-aloud read the code aloud, and a link inside
it listed in the links panel. A longer fence meant to hold
a shorter one (```` holding ```) closed at the inner run,
mangling the block and leaving a stray empty code block.

After: a fence opens with a run of 3+ backticks or tildes
and closes only on a run of the same marker at least as
long, in both UIs. Tilde and nested fences render, copy,
list and stay unspoken exactly like backtick ones; a fence
inside a details fold stays folded and still lists in the
code panel. Raw text is unmutated.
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
class FenceMarkTests(unittest.TestCase):
    def _run(self):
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
    ";return {parseCodeSegments, extractEntryCode," +
    " extractEntryLinks, readAloudSpeechText};")();
  const tilde = "Here:\n~~~python\nprint('hi')\n" +
    "~~~\nDone.";
  const nested = "````md\n```js\ninner();\n```\n````\n" +
    "after";
  const folded = "<details>\n<summary>Log</summary>\n" +
    "~~~log\nline one\n~~~\n</details>";
  return {
    tilde: f.parseCodeSegments(tilde),
    tildeInfo: f.parseCodeSegments(
      "~~~js title=app.js\nconst y = `tick`;\n~~~"),
    nested: f.parseCodeSegments(nested),
    nested5: f.parseCodeSegments(
      "`````\n````\nx\n````\n`````"),
    closeLonger: f.parseCodeSegments(
      "```js\nlet a = 1;\n````\nafter"),
    mismatch: f.parseCodeSegments(
      "```js\nlet a = 1;\n~~~\nlet b = 2;\n```"),
    mismatch2: f.parseCodeSegments(
      "~~~js\nlet a = 1;\n```\nlet b = 2;\n~~~"),
    shorter: f.parseCodeSegments(
      "````js\nlet a = 1;\n```\nlet b = 2;\n````"),
    unclosedTilde: f.parseCodeSegments(
      "~~~js\nlet a = 1;"),
    plain: f.parseCodeSegments(
      "```python\nprint('hi')\n```"),
    folded: f.parseCodeSegments(folded),
    panel: f.extractEntryCode(tilde + "\n" + nested),
    panelFolded: f.extractEntryCode(folded),
    links: f.extractEntryLinks(
      "~~~md\n[hidden](https://hidden.example)\n~~~\n" +
      "````\n```\n[also](https://also.example)\n```\n" +
      "````\n[open](https://open.example)"),
    speech: f.readAloudSpeechText(
      "Before\n~~~python\nsecret_code()\n~~~\n" +
      "````\n```\nmore_secret()\n```\n````\nAfter"),
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_fence_markers_both_uis(self):
        for got in self._run():
            self.assertEqual(
                [s["type"] for s in got["tilde"]],
                ["text", "code", "text"])
            self.assertEqual(got["tilde"][1]["lang"],
                             "python")
            self.assertEqual(got["tilde"][1]["code"],
                             "print('hi')")
            self.assertEqual(got["tildeInfo"][0]["lang"],
                             "js")
            self.assertEqual(got["tildeInfo"][0]["code"],
                             "const y = `tick`;")
            self.assertEqual(
                [s["type"] for s in got["nested"]],
                ["code", "text"])
            self.assertEqual(got["nested"][0]["lang"],
                             "md")
            self.assertEqual(
                got["nested"][0]["code"],
                "```js\ninner();\n```")
            self.assertEqual(len(got["nested5"]), 1)
            self.assertEqual(got["nested5"][0]["code"],
                             "````\nx\n````")
            self.assertEqual(
                [s["type"] for s in got["closeLonger"]],
                ["code", "text"])
            self.assertEqual(got["mismatch"][0]["code"],
                             "let a = 1;\n~~~\nlet b = 2;")
            self.assertEqual(got["mismatch2"][0]["code"],
                             "let a = 1;\n```\nlet b = 2;")
            self.assertEqual(
                got["shorter"][0]["code"],
                "let a = 1;\n```\nlet b = 2;")
            self.assertEqual(
                got["unclosedTilde"][0]["type"], "code")
            self.assertEqual(got["plain"][0]["lang"],
                             "python")
            self.assertEqual(
                [s["type"] for s in got["folded"]],
                ["text"],
                "folded tilde fence stays in its fold")
            self.assertEqual(
                [(c["lang"], c["code"])
                 for c in got["panel"]],
                [("python", "print('hi')"),
                 ("md", "```js\ninner();\n```")])
            self.assertEqual(
                [(c["lang"], c["code"])
                 for c in got["panelFolded"]],
                [("log", "line one")])
            self.assertEqual(
                [link["href"] for link in got["links"]],
                ["https://open.example"])
            self.assertNotIn("secret", got["speech"])
            self.assertIn("Code block skipped",
                          got["speech"])
            self.assertIn("Before", got["speech"])
            self.assertIn("After", got["speech"])


if __name__ == "__main__":
    unittest.main()
