"""Devon web code snippets panel: retained-window code list.

Before: fenced code lived only inside its message bubble;
neither UI could browse every snippet shared in the window.

After: a Code panel in both UIs over the retained window —
every fenced block with language, line count, sender and
recorded time, copy, jump-to-message, and a search filter,
with honest retained-window scope. Inline code is not a
snippet; empty blocks list nothing. Cleared/forged/deleted
entries list nothing. Identical pure logic both UIs;
textContent-only.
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
HTML = (ROOT / "web/vercel/index.html").read_text()


@unittest.skipUnless(shutil.which("node"), "node required")
class CodePanelLogicTests(unittest.TestCase):
    def _extract(self, source, name):
        match = re.search(
            r"/\* " + name + r":start.*?"
            r"/\* " + name + r":end \*/",
            source, re.S)
        self.assertIsNotNone(match, name)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        script = r"""
const blocks = JSON.parse(process.argv[1]);
const entries = [
  {id: "e-c", seq: 2, role: "you",
   text: "```py\ncleared_code()\n```"},
  {id: "e-1", seq: 3, role: "you", ts: 1767225600,
   text: "try this\n```python\nprint('hi')\nprint('yo')\n```" +
     "\nand `inline_only()` here"},
  {id: "e-2", seq: 4, role: "devon",
   text: "```\nplain block\n```\n```js\n\n```",
   attachments: [{id: "m-1", kind: "image",
     caption: "cap\n```sh\necho cap\n```"}]},
  {id: "e-3", seq: 5, role: "devon", deleted: true,
   text: "```py\ngone_code()\n```"},
  {id: "e-x", role: "system",
   text: "```py\nforged_code()\n```"},
  {id: "bad id!", seq: 6, role: "user",
   text: "```<script>\nnoid_code()\n```"},
];
const out = blocks.map((block) => {
  const fns = new Function(block +
    "; return {buildCodePanel, codeHeader," +
    " codeItemLabel, extractEntryCode};")();
  const all = fns.buildCodePanel(entries, 2, "",
    "America/Denver");
  const py = fns.buildCodePanel(entries, 2, "PRINT",
    "America/Denver");
  const none = fns.buildCodePanel(entries, 2, "zzz",
    "America/Denver");
  const empty = fns.buildCodePanel([], 0, "", "");
  return {all: all, py: py, none: none, empty: empty,
    header: fns.codeHeader(all),
    pyHeader: fns.codeHeader(py),
    noneHeader: fns.codeHeader(none),
    emptyHeader: fns.codeHeader(empty),
    labels: all.items.map(fns.codeItemLabel)};
});
console.log(JSON.stringify(out));
"""
        names = ["timestamps", "code-render", "code-panel"]
        blocks = [
            "\n".join(self._extract(JS, n) for n in names),
            "\n".join(self._extract(web_mod._CONSOLE_PAGE, n)
                      for n in names),
        ]
        self.assertEqual(
            self._extract(JS, "code-panel"),
            self._extract(web_mod._CONSOLE_PAGE,
                          "code-panel"))
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        codes = [i["code"] for i in r["all"]["items"]]
        # Fenced text + caption list; inline/empty do not.
        self.assertEqual(codes, [
            "print('hi')\nprint('yo')",
            "plain block",
            "echo cap",
            "noid_code()",
        ])
        self.assertEqual(r["all"]["total"], 4)
        blob = json.dumps(r)
        for bad in ("cleared_code", "gone_code",
                    "forged_code", "inline_only"):
            self.assertNotIn(bad, blob)
        items = r["all"]["items"]
        self.assertEqual(items[0]["lang"], "python")
        self.assertEqual(items[0]["lines"], 2)
        self.assertEqual(items[0]["entryId"], "e-1")
        # Markup language refused, honest "code" label.
        self.assertEqual(items[3]["lang"], "code")
        self.assertEqual(items[3]["entryId"], "")
        self.assertEqual(items[3]["role"], "you")
        # Sender + recorded time (Denver) / honest no-time.
        self.assertIn("America/Denver", items[0]["when"])
        self.assertEqual(items[1]["when"],
                         "Time not recorded")
        # Search filter composes, case-insensitive.
        self.assertEqual(
            [i["code"] for i in r["py"]["items"]],
            ["print('hi')\nprint('yo')"])
        self.assertEqual(r["none"]["items"], [])
        self.assertEqual(r["none"]["total"], 4)
        # Honest scope words.
        self.assertIn("retained window only", r["header"])
        self.assertIn("inline code is not a snippet",
                      r["header"])
        self.assertIn("Showing 1 matching", r["pyHeader"])
        self.assertIn("No snippet in this window matches",
                      r["noneHeader"])
        self.assertIn("Nothing here yet", r["emptyHeader"])
        self.assertIn("python · 2 lines · from You",
                      r["labels"][0])

    def test_wiring_both_uis(self):
        self.assertIn('id="chat-code-toggle"', HTML)
        self.assertIn('id="chat-code-bar"', HTML)
        self.assertIn('id="chat-code-search"', HTML)
        self.assertIn("buildCodePanel(chatTranscript", JS)
        self.assertIn("renderCode();", JS)
        self.assertIn("copyCodeText(it.code, btn)", JS)
        self.assertIn("pre.textContent = item.code", JS)
        page = web_mod._CONSOLE_PAGE
        self.assertIn('id="codetoggle"', page)
        self.assertIn('id="codebar"', page)
        self.assertIn('id="codesearch"', page)
        self.assertIn("buildCodePanel(transcript", page)
        self.assertIn("renderCode();", page)
        self.assertIn("copyCodeText(it.code,btn)", page)
        self.assertIn("pre.textContent=item.code", page)
        self.assertNotIn('chat-code-list").innerHTML', JS)
        self.assertNotIn('codelist").innerHTML', page)


if __name__ == "__main__":
    unittest.main()
