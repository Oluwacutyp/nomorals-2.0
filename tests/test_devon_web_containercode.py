"""Devon web code inside quote/alert containers.

Before: a fenced block inside a blockquote or a
GitHub-style alert rendered as code, but read-aloud
read the code aloud (and spoke the [!WARNING]
marker and quoted heading hashes), a URL inside it
listed in the links panel, and the code panel listed
nothing. Nested-quote code and a quoted <pre> had
the same panel gap.

After: container code is treated like top-level
code everywhere -- speech skips it, links inside it
never list, the code panel lists it with its
language -- while quoted prose, headings and alert
titles speak as words. Raw text is unmutated.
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
class ContainerCodeTests(unittest.TestCase):
    def test_container_code_both_uis(self):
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
        for marker in ("code-render", "rich-render",
                       "links-panel", "code-panel"):
            self.assertEqual(
                _grab(JS, "/* %s:start" % marker,
                      "/* %s:end */" % marker),
                _grab(CONSOLE, "/* %s:start" % marker,
                      "/* %s:end */" % marker),
                "%s block must be identical" % marker)
        script = r"""
const blocks = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    ";return {parseRichBlocks, extractEntryCode," +
    " extractEntryLinks, readAloudSpeechText};")();
  const quoted = "> Try this:\n> ```js\n" +
    "> fetch(\"https://example.com/x\")\n> ```\n\n" +
    "see [docs](https://example.com)";
  const alert = "> [!WARNING]\n> Careful:\n" +
    "> ```py\n> boom()\n> ```";
  const nested = "> outer\n> > ```js\n" +
    "> > const y = 2;\n> > ```\n> back";
  const quotedPre = "> <pre>const x = 1;</pre>";
  const alertPre = "> [!NOTE]\n" +
    "> <pre class=\"language-py\">print(1)</pre>";
  const quotedHead = "> ## Quoted head\n> body";
  const topCode = "```js\nconst z = 3;\n```";
  const proseQuote = "> just words\n> more words";
  return {
    quotedBlocks: f.parseRichBlocks(quoted)
      .map(function (b) { return [b.type, b.text]; }),
    quotedCode: f.extractEntryCode(quoted),
    quotedLinks: f.extractEntryLinks(quoted),
    quotedSpeech: f.readAloudSpeechText(quoted),
    alertCode: f.extractEntryCode(alert),
    alertSpeech: f.readAloudSpeechText(alert),
    nestedCode: f.extractEntryCode(nested),
    nestedSpeech: f.readAloudSpeechText(nested),
    quotedPreCode: f.extractEntryCode(quotedPre),
    alertPreCode: f.extractEntryCode(alertPre),
    quotedHeadSpeech: f.readAloudSpeechText(quotedHead),
    topCode: f.extractEntryCode(topCode),
    proseSpeech: f.readAloudSpeechText(proseQuote),
  };
});
console.log(JSON.stringify(out));
"""
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertEqual(out[0], out[1], "both UIs agree")
        got = out[0]
        self.assertEqual(got["quotedBlocks"][0][0], "quote")
        self.assertEqual(got["quotedCode"], [{
            "lang": "js",
            "code": 'fetch("https://example.com/x")'}])
        self.assertEqual(got["quotedLinks"], [{
            "href": "https://example.com",
            "label": "docs"}])
        self.assertIn("Code block skipped",
                      got["quotedSpeech"])
        self.assertNotIn("fetch", got["quotedSpeech"])
        self.assertIn("Try this", got["quotedSpeech"])
        self.assertIn("see docs", got["quotedSpeech"])
        self.assertEqual(got["alertCode"], [{
            "lang": "py", "code": "boom()"}])
        self.assertIn("Warning", got["alertSpeech"])
        self.assertNotIn("[!", got["alertSpeech"])
        self.assertNotIn("boom", got["alertSpeech"])
        self.assertEqual(got["nestedCode"], [{
            "lang": "js", "code": "const y = 2;"}])
        self.assertNotIn("const y", got["nestedSpeech"])
        self.assertNotIn(">", got["nestedSpeech"])
        self.assertIn("outer", got["nestedSpeech"])
        self.assertIn("back", got["nestedSpeech"])
        self.assertEqual(got["quotedPreCode"], [{
            "lang": "code", "code": "const x = 1;"}])
        self.assertEqual(got["alertPreCode"], [{
            "lang": "py", "code": "print(1)"}])
        self.assertEqual(got["quotedHeadSpeech"],
                         "Quoted head. body")
        self.assertEqual(got["topCode"], [{
            "lang": "js", "code": "const z = 3;"}])
        self.assertEqual(got["proseSpeech"],
                         "just words. more words")


if __name__ == "__main__":
    unittest.main()
