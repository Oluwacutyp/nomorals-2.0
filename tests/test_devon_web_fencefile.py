"""Devon web filename-only fence info.

Before: a fence naming only its file --
```` ```src/app.py ```` -- lost the filename
entirely in both UIs (header and code panel both
said plain "code", panel search missed it), and
```` ```app.py ```` mislabelled the filename as
the language, though the same name after a
language (```` ```python src/app.py ````) already
rode as the title.

After: a filename or path as the whole info
string rides as the title with the extension as
the language, highlight and line-number metadata
still ride, a dotted language name (node.js,
python3.11) and a plain language stay languages,
and speech still skips the block whole.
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
class FenceFileTests(unittest.TestCase):
    def test_fence_file_both_uis(self):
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
    "\nfunction stampParts() { return null; }" +
    ";return {parseCodeSegments, extractEntryCode," +
    " codeBlockLabel, buildCodePanel, codeItemLabel," +
    " readAloudSpeechText};")();
  const cases = {
    fileOnly: "```app.py\nprint(1)\n```",
    pathOnly: "```src/app.py\nprint(1)\n```",
    pathJs: "```web/vercel/app.js\nx()\n```",
    dotPath: "```./scripts/run.sh\necho hi\n```",
    winPath: "```src\\main.rs\nfn main() {}\n```",
    dotfile: "```.gitignore\n*.pyc\n```",
    fileHl: "```app.py {1}\nprint(1)\nprint(2)\n```",
    fileNums: "```src/main.rs showLineNumbers\n" +
      "fn main() {}\n```",
    fileKeyed: "```app.py title=\"other.py\"\n" +
      "print(1)\n```",
    langDot: "```node.js\nx()\n```",
    version: "```python3.11\nprint(1)\n```",
    plain: "```python\nprint(1)\n```",
    docker: "```Dockerfile\nFROM x\n```",
    unknown: "```foobar\nx\n```",
    junkPath: "```src/\nx\n```"
  };
  const o = {};
  Object.keys(cases).forEach(function (k) {
    const seg = f.parseCodeSegments(cases[k])[0];
    o[k] = {
      seg: seg,
      label: seg ? f.codeBlockLabel(
        seg.lang, seg.title) : null,
      code: f.extractEntryCode(cases[k]),
      speech: f.readAloudSpeechText(cases[k])
    };
  });
  const entries = [{ role: "devon", seq: 5, ts: 0,
    id: "e1", text: cases.pathOnly }];
  o.panelAll = f.buildCodePanel(entries, 0, "", "UTC");
  o.panelSearch = f.buildCodePanel(
    entries, 0, "src/app.py", "UTC");
  o.itemLabel = o.panelAll.items.length
    ? f.codeItemLabel(o.panelAll.items[0]) : "";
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
        self.assertEqual(o["fileOnly"]["seg"], {
            "type": "code", "lang": "py",
            "code": "print(1)", "title": "app.py"})
        self.assertEqual(o["fileOnly"]["label"],
                         "app.py · py")
        self.assertEqual(o["pathOnly"]["seg"], {
            "type": "code", "lang": "py",
            "code": "print(1)", "title": "src/app.py"})
        self.assertEqual(o["pathOnly"]["code"], [{
            "lang": "py", "code": "print(1)",
            "title": "src/app.py"}])
        self.assertEqual(o["pathJs"]["seg"]["lang"], "js")
        self.assertEqual(o["pathJs"]["seg"]["title"],
                         "web/vercel/app.js")
        self.assertEqual(o["dotPath"]["seg"]["lang"], "sh")
        self.assertEqual(o["dotPath"]["seg"]["title"],
                         "./scripts/run.sh")
        self.assertEqual(o["winPath"]["seg"]["lang"], "rs")
        self.assertEqual(o["winPath"]["seg"]["title"],
                         "src\\main.rs")
        self.assertEqual(o["dotfile"]["seg"]["title"],
                         ".gitignore")
        self.assertEqual(o["fileHl"]["seg"]["title"],
                         "app.py")
        self.assertEqual(o["fileHl"]["seg"]["highlight"],
                         [1])
        self.assertEqual(o["fileNums"]["seg"]["title"],
                         "src/main.rs")
        self.assertTrue(
            o["fileNums"]["seg"]["lineNumbers"])
        self.assertEqual(o["fileKeyed"]["seg"]["lang"],
                         "py")
        self.assertEqual(o["fileKeyed"]["seg"]["title"],
                         "other.py")
        # Dotted language names and plain languages
        # stay languages, never fake filenames.
        self.assertEqual(o["langDot"]["seg"], {
            "type": "code", "lang": "node.js",
            "code": "x()"})
        self.assertEqual(o["version"]["seg"]["lang"],
                         "python3.11")
        self.assertNotIn("title", o["version"]["seg"])
        self.assertEqual(o["plain"]["seg"], {
            "type": "code", "lang": "python",
            "code": "print(1)"})
        self.assertEqual(o["docker"]["seg"]["lang"],
                         "dockerfile")
        self.assertNotIn("title", o["docker"]["seg"])
        self.assertEqual(o["unknown"]["seg"]["lang"],
                         "foobar")
        self.assertNotIn("title", o["junkPath"]["seg"])
        self.assertEqual(o["pathOnly"]["speech"],
                         "Code block skipped.")
        self.assertEqual(
            o["panelAll"]["items"][0]["title"],
            "src/app.py")
        self.assertEqual(len(o["panelSearch"]["items"]), 1)
        self.assertIn("src/app.py · py", o["itemLabel"])


if __name__ == "__main__":
    unittest.main()
