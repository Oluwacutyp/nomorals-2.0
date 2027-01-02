"""Devon web fence title / filename metadata.

Before: ```` ```python title="app.py" ```` rendered with
only a "python" header -- the filename Devon named was
dropped in both UIs and in the code panel, and the
colon form ```` ```python:app.py ```` lost the language
too, labelling the block plain "code".

After: title/filename/file/name metadata, the colon
form, a bare path after the language and a <pre> title
all reach the code header and the code panel (label
and search); highlight metadata such as {1,3} and
showLineNumbers stays metadata, never a fake title,
and raw text is unmutated.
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
class FenceTitleTests(unittest.TestCase):
    def test_fence_title_both_uis(self):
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
        # Render wiring: header + Copy label carry title.
        self.assertTrue(
            "codeBlockLabel(seg.lang, seg.title)" in JS)
        self.assertTrue(
            "codeBlockLabel(seg.lang,seg.title)" in CONSOLE)
        script = r"""
const blocks = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    "\nfunction stampParts() { return null; }" +
    ";return {parseCodeSegments, extractEntryCode," +
    " extractEntryLinks, codeBlockLabel, buildCodePanel," +
    " codeItemLabel, readAloudSpeechText};")();
  const cases = {
    title: "```python title=\"src/app.py\"\n" +
      "print(1)\n```",
    filename: "```ts filename=src/index.ts\nx\n```",
    fileQuote: "```js file='my app.js'\ny\n```",
    colon: "```python:app.py\nprint(1)\n```",
    barePath: "```python src/app.py\nprint(1)\n```",
    bareQuoted: "```python \"app.py\"\nprint(1)\n```",
    noLang: "``` title=\"notes.txt\"\nhello\n```",
    tilde: "~~~rust title=\"main.rs\"\nfn main() {}\n~~~",
    meta: "```python {1,3} showLineNumbers\n" +
      "print(1)\n```",
    plain: "```python\nprint(1)\n```",
    quoted: "> ```python title=\"q.py\"\n> x\n> ```",
    pre: "<pre title=\"app.py\">" +
      "<code class=\"language-python\">" +
      "print(1)</code></pre>",
    preData: "<pre data-filename=\"data.csv\">" +
      "a,b</pre>",
    longTitle: "```python title=\"" +
      "a".repeat(200) + ".py\"\nx\n```",
    markupTitle: "```python title=\"<b>app.py</b>\"\n" +
      "x\n```",
    urlTitle: "```python title=" +
      "\"https://example.com/hidden\"\nx\n```"
  };
  const o = {};
  Object.keys(cases).forEach(function (k) {
    o[k] = {
      seg: f.parseCodeSegments(cases[k]),
      code: f.extractEntryCode(cases[k]),
      panel: f.extractEntryLinks(cases[k]),
      speech: f.readAloudSpeechText(cases[k])
    };
  });
  o.label = f.codeBlockLabel("python", "src/app.py");
  o.labelPlain = f.codeBlockLabel("python");
  o.labelNoLang = f.codeBlockLabel("", "notes.txt");
  const entries = [{ role: "devon", seq: 5, ts: 0,
    id: "e1", text: cases.title }];
  o.panelAll = f.buildCodePanel(entries, 0, "", "UTC");
  o.panelSearch = f.buildCodePanel(
    entries, 0, "app.py", "UTC");
  o.panelMiss = f.buildCodePanel(
    entries, 0, "zzz", "UTC");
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
        self.assertEqual(o["title"]["seg"][0], {
            "type": "code", "lang": "python",
            "code": "print(1)", "title": "src/app.py"})
        self.assertEqual(o["title"]["code"], [{
            "lang": "python", "code": "print(1)",
            "title": "src/app.py"}])
        self.assertEqual(o["filename"]["seg"][0]["lang"],
                         "ts")
        self.assertEqual(
            o["filename"]["seg"][0]["title"],
            "src/index.ts")
        self.assertEqual(o["fileQuote"]["seg"][0]["title"],
                         "my app.js")
        self.assertEqual(o["colon"]["seg"][0], {
            "type": "code", "lang": "python",
            "code": "print(1)", "title": "app.py"})
        self.assertEqual(o["barePath"]["seg"][0]["title"],
                         "src/app.py")
        self.assertEqual(
            o["bareQuoted"]["seg"][0]["title"], "app.py")
        self.assertEqual(o["noLang"]["seg"][0]["lang"], "")
        self.assertEqual(o["noLang"]["seg"][0]["title"],
                         "notes.txt")
        self.assertEqual(o["tilde"]["seg"][0]["title"],
                         "main.rs")
        self.assertEqual(o["meta"]["seg"][0], {
            "type": "code", "lang": "python",
            "code": "print(1)", "highlight": [1, 3],
            "lineNumbers": True})
        self.assertEqual(o["plain"]["seg"][0], {
            "type": "code", "lang": "python",
            "code": "print(1)"})
        self.assertEqual(o["quoted"]["code"], [{
            "lang": "python", "code": "x",
            "title": "q.py"}])
        self.assertEqual(o["pre"]["code"], [{
            "lang": "python", "code": "print(1)",
            "title": "app.py"}])
        self.assertEqual(o["preData"]["code"], [{
            "lang": "code", "code": "a,b",
            "title": "data.csv"}])
        self.assertLessEqual(
            len(o["longTitle"]["seg"][0]["title"]), 120)
        self.assertEqual(
            o["markupTitle"]["seg"][0]["title"],
            "<b>app.py</b>")
        self.assertEqual(o["urlTitle"]["panel"], [])
        self.assertEqual(o["title"]["speech"],
                         "Code block skipped.")
        self.assertEqual(o["label"], "src/app.py · python")
        self.assertEqual(o["labelPlain"], "python")
        self.assertEqual(o["labelNoLang"],
                         "notes.txt · code")
        self.assertEqual(o["panelAll"]["items"][0]["title"],
                         "src/app.py")
        self.assertEqual(len(o["panelSearch"]["items"]), 1)
        self.assertEqual(len(o["panelMiss"]["items"]), 0)
        self.assertIn("src/app.py · python", o["itemLabel"])


if __name__ == "__main__":
    unittest.main()
