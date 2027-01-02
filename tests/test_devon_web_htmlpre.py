"""Devon web <pre> blocks.

Before: a <pre> block a model copies from a web page
(code, logs, terminal output) rendered as literal tag
soup in one paragraph in both UIs -- indentation lost,
no code label or Copy, a link inside it listed in the
links panel, read-aloud read the code aloud, and the
code panel listed nothing. Audit148 converted the
other block tags but left <pre> literal.

After: a line-start <pre> converts to the same fenced
code block as markdown (language from a language-*
class on <pre> or its <code>, highlight spans stripped,
entities decoded, indentation kept), so it renders
with label and Copy, lists in the code panel, lists
nothing in the links panel, and speech skips it like
any fence. Prose mentions, code spans and unclosed
<pre> stay literal; raw text is unmutated.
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
class HtmlPreTests(unittest.TestCase):
    def test_pre_block_renders_both_uis(self):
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
        for marker in ("rich-render", "links-panel",
                       "code-panel"):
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
    ";return {parseRichBlocks, parseCodeSegments," +
    " extractEntryCode, extractEntryLinks," +
    " readAloudSpeechText};")();
  function segs(text) {
    return f.parseCodeSegments(
      f.parseRichBlocks(text).map(function (b) {
        return b.text || "";
      }).join("\n\n") === text ? text : text);
  }
  const plain = "Run this:\n\n<pre>line1\n" +
    "  indented x\nline3</pre>\n\ndone";
  const coded = '<pre><code class="language-py">' +
    "x = 1 &lt; 2\nprint(x)</code></pre>";
  const highlighted = '<pre class="language-js">' +
    '<code><span class="k">const</span> ' +
    '<span class="n">x</span> = 1;</code></pre>';
  const htmlInside = "<pre>&lt;div&gt;hi" +
    "&lt;/div&gt;\n<a href=\"https://example.com\">" +
    "not a link</a></pre>";
  const fenceInside = "<pre>```\ninner\n```</pre>";
  const prose = "Use the <pre> tag for code " +
    "and </pre> to close it.";
  const codeSpan = "`<pre>hi</pre>` is code";
  const unclosed = "<pre>never closed\nmore";
  const empty = "before\n\n<pre>   </pre>\n\nafter";
  const quoted = "> <pre>quoted code</pre>";
  return {
    plainBlocks: f.parseRichBlocks(plain)
      .map(function (b) { return [b.type, b.text]; }),
    plainCode: f.extractEntryCode(plain),
    codedCode: f.extractEntryCode(coded),
    highlightedCode: f.extractEntryCode(highlighted),
    htmlCode: f.extractEntryCode(htmlInside),
    htmlLinks: f.extractEntryLinks(htmlInside),
    fenceCode: f.extractEntryCode(fenceInside),
    plainSpeech: f.readAloudSpeechText(plain),
    codedSpeech: f.readAloudSpeechText(coded),
    prose: f.parseRichBlocks(prose)
      .map(function (b) { return [b.type, b.text]; }),
    codeSpan: f.parseRichBlocks(codeSpan)
      .map(function (b) { return [b.type, b.text]; }),
    unclosed: f.parseRichBlocks(unclosed)
      .map(function (b) { return [b.type, b.text]; }),
    empty: f.parseRichBlocks(empty)
      .map(function (b) { return [b.type, b.text]; }),
    quoted: f.parseRichBlocks(quoted)
      .map(function (b) { return [b.type, b.text]; }),
    quotedCode: f.extractEntryCode(
      f.parseRichBlocks(quoted)[0].text),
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
        # The fence rides in a paragraph block's text;
        # appendRichBlocks segments it into a code block.
        self.assertEqual(got["plainBlocks"][0],
                         ["paragraph", "Run this:"])
        self.assertIn("```\nline1\n  indented x\n"
                      "line3\n```",
                      got["plainBlocks"][1][1])
        self.assertEqual(got["plainBlocks"][2],
                         ["paragraph", "done"])
        self.assertEqual(got["plainCode"], [{
            "lang": "code",
            "code": "line1\n  indented x\nline3"}])
        self.assertEqual(got["codedCode"], [{
            "lang": "py",
            "code": "x = 1 < 2\nprint(x)"}])
        self.assertEqual(got["highlightedCode"], [{
            "lang": "js", "code": "const x = 1;"}])
        self.assertEqual(got["htmlCode"], [{
            "lang": "code",
            "code": "<div>hi</div>\nnot a link"}])
        self.assertEqual(got["htmlLinks"], [])
        self.assertEqual(got["fenceCode"], [{
            "lang": "code",
            "code": "```\ninner\n```"}])
        self.assertIn("Code block skipped",
                      got["plainSpeech"])
        self.assertNotIn("indented", got["plainSpeech"])
        self.assertNotIn("print", got["codedSpeech"])
        self.assertEqual(got["prose"], [[
            "paragraph",
            "Use the <pre> tag for code "
            "and </pre> to close it."]])
        self.assertEqual(got["codeSpan"], [[
            "paragraph", "`<pre>hi</pre>` is code"]])
        self.assertEqual(got["unclosed"], [[
            "paragraph", "<pre>never closed\nmore"]])
        self.assertEqual(got["empty"], [
            ["paragraph", "before"],
            ["paragraph", "after"]])
        self.assertEqual(got["quoted"][0][0], "quote")
        self.assertEqual(got["quotedCode"], [{
            "lang": "code", "code": "quoted code"}])


if __name__ == "__main__":
    unittest.main()
