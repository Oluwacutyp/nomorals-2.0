"""Devon web read-aloud / links panel code spans.

Before: a code span's contents were restored into
the speech pipeline and re-read as markdown, so
`- [ ] not a task` spoke "Unchecked: not a task",
`[!NOTE] x` spoke as an alert, a link or image in
code spoke as a real link/image, a URL in code
spoke as "`link", entities in code decoded, tags
in code stripped, and a pipe in a code table cell
split the cell. The links panel dropped code words
from labels ([`npm test`](...) listed under the
bare address).

After: code contents stay placeholdered through
the whole speech pipeline and restore literal at
the end; panel labels carry the code words. Real
tasks, alerts, links and tables speak/list as
before, and spoiler-hidden code stays hidden.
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
class SpeechCodeTests(unittest.TestCase):
    def test_speech_code_both_uis(self):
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
        for name in ("function readAloudSpeechText",
                     "function extractEntryLinks"):
            self.assertEqual(
                _grab(JS, name, "\n}\n"),
                _grab(CONSOLE, name, "\n}\n"),
                name + " must be identical")
        script = r"""
const blocks = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    "\nfunction stampParts() { return null; }" +
    ";return {readAloudSpeechText," +
    "extractEntryLinks};")();
  const cases = {
    codeTask: "`- [ ] not a task` shown",
    codeTaskDone: "`- [x] done in code` shown",
    multiCodeTask: "``- [ ] double`` shown",
    codeAlert: "`[!NOTE] not alert` shown",
    codeHeading: "`## Title` shown",
    codeRule: "before\n\n`---`\n\nafter",
    codeSetext: "Title\n`===`",
    codeDefColon: "Term\n`: not def`",
    codeQuoteTask: "> `- [x] quoted code`",
    codeLink: "`[docs](https://example.com)` shown",
    codeImg: "`![alt](https://example.com/i.png)` shown",
    codeUrl: "`https://example.com/path` shown",
    codeEntity: "`&amp; &copy;` shown",
    codeTag: "`<b>bold tag</b>` shown",
    codeDiscord: "`<@123>` shown",
    codePipeCell: "| A |\n|---|\n| `x|y` |",
    codeInLabel: "[`npm test`](https://example.com) run",
    codeInAlt: "![`cat` pic](https://example.com/i.png) shown",
    codeWordsLabel:
      "[run `npm test` now](https://example.com) go",
    spoilerCode: "||`secret code`|| shown",
    realTask: "- [x] real done\n- [ ] real open",
    realAlert: "> [!NOTE]\n> remember this",
    realLink: "[docs](https://example.com) shown",
    plainCode: "run `npm test` now",
  };
  const o = {};
  for (const k of Object.keys(cases)) {
    o[k] = {
      speech: f.readAloudSpeechText(cases[k]),
      links: f.extractEntryLinks(cases[k]),
    };
  }
  return o;
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        both = json.loads(proc.stdout)
        self.assertEqual(both[0], both[1],
                         "both UIs must agree")
        o = both[0]

        def speech(key):
            return o[key]["speech"]

        self.assertEqual(speech("codeTask"),
                         "- [ ] not a task shown")
        self.assertEqual(speech("codeTaskDone"),
                         "- [x] done in code shown")
        self.assertEqual(speech("multiCodeTask"),
                         "- [ ] double shown")
        self.assertEqual(speech("codeAlert"),
                         "[!NOTE] not alert shown")
        self.assertEqual(speech("codeHeading"),
                         "## Title shown")
        self.assertEqual(speech("codeRule"),
                         "before. ---. after")
        self.assertIn("===", speech("codeSetext"))
        self.assertEqual(speech("codeDefColon"),
                         "Term. : not def")
        self.assertEqual(speech("codeQuoteTask"),
                         "- [x] quoted code")
        self.assertEqual(
            speech("codeLink"),
            "[docs](https://example.com) shown")
        self.assertEqual(
            speech("codeImg"),
            "![alt](https://example.com/i.png) shown")
        self.assertEqual(
            speech("codeUrl"),
            "https://example.com/path shown")
        self.assertEqual(speech("codeEntity"),
                         "&amp; &copy; shown")
        self.assertEqual(speech("codeTag"),
                         "<b>bold tag</b> shown")
        self.assertEqual(speech("codeDiscord"),
                         "<@123> shown")
        self.assertEqual(speech("codePipeCell"), "A. x|y")
        self.assertEqual(speech("codeInLabel"),
                         "npm test run")
        self.assertEqual(speech("codeInAlt"),
                         "Image: cat pic. shown")
        self.assertEqual(speech("spoilerCode"),
                         "Spoiler hidden. shown")
        self.assertNotIn("secret", speech("spoilerCode"))
        self.assertEqual(
            speech("realTask"),
            "Checked: real done. Unchecked: real open")
        self.assertEqual(speech("realAlert"),
                         "Note. remember this")
        self.assertEqual(speech("realLink"), "docs shown")
        self.assertEqual(speech("plainCode"),
                         "run npm test now")
        # Panel: code words ride in labels; a link
        # inside code lists nothing.
        self.assertEqual(o["codeLink"]["links"], [])
        self.assertEqual(o["codeImg"]["links"], [])
        self.assertEqual(o["codeUrl"]["links"], [])
        self.assertEqual(
            o["codeInLabel"]["links"],
            [{"href": "https://example.com",
              "label": "npm test"}])
        self.assertEqual(
            o["codeInAlt"]["links"],
            [{"href": "https://example.com/i.png",
              "label": "cat pic"}])
        self.assertEqual(
            o["codeWordsLabel"]["links"],
            [{"href": "https://example.com",
              "label": "run npm test now"}])


if __name__ == "__main__":
    unittest.main()
