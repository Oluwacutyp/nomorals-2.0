"""Devon web GFM completion: strikethrough and task lists.

Before: the rich renderer handled bold/italic/links/lists/
headings/quotes/tables, but the two other GitHub-flavoured
markdown forms Devon replies routinely use rendered as raw
punctuation in both UIs: ``~~old price~~`` showed literal
tildes and a checklist ``- [ ] todo`` / ``- [x] done`` showed
literal brackets, with no done/not-done state at all.

After: the identical pure rich-render block in both UIs
parses ``~~...~~`` into a del token (single tildes, unclosed
or empty pairs and escaped tildes stay literal, code spans
still win) and ``[ ]``/``[x]`` list markers into task items
with the marker stripped. Rendering builds an <s> node and a
disabled checkbox naming Done/Not done from textContent/text
nodes only; raw text is never mutated, so search, export and
quotes still see exactly what Devon sent.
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
CSS = (ROOT / "web/vercel/styles.css").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


@unittest.skipUnless(shutil.which("node"), "node required")
class GfmTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* rich-render:start.*?"
            r"/\* rich-render:end \*/", source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure rich-render block must be identical")
        script = """
const blocks = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {parseRichInline, parseRichBlocks};")();
  return {
    strike: f.parseRichInline("was ~~old price~~ now"),
    nested: f.parseRichInline("~~**gone**~~ and **~~both~~**"),
    single: f.parseRichInline("~approx~ and ~5 or ~10 min"),
    unclosed: f.parseRichInline("a ~~lonely and ~~~~ empty"),
    spaced: f.parseRichInline("~~ spaced ~~ stays"),
    escaped: f.parseRichInline("not \\\\~~struck\\\\~~ here"),
    codeFirst: f.parseRichInline("run `~~not struck~~` now"),
    tasks: f.parseRichBlocks(
      "- [ ] todo\\n- [x] done\\n- [X] Done too\\n" +
      "- plain\\n- [ ]\\n- [] no\\n- [y] no\\n" +
      "- [ ] **bold** task\\n  continued"),
    orderedTask: f.parseRichBlocks("1. [ ] first\\n2. [x] second"),
    paraTask: f.parseRichBlocks("[ ] not a list"),
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1],
                         "both UIs parse identically")
        r = results[0]
        self.assertEqual(r["strike"], [
            {"type": "text", "text": "was "},
            {"type": "del",
             "children": [{"type": "text", "text": "old price"}]},
            {"type": "text", "text": " now"}])
        self.assertEqual(r["nested"][0]["type"], "del")
        self.assertEqual(r["nested"][0]["children"][0]["type"],
                         "strong")
        self.assertEqual(r["nested"][2]["type"], "strong")
        self.assertEqual(r["nested"][2]["children"][0]["type"],
                         "del")
        # Single tilde is subscript now (audit157):
        # ~approx~ subs, spaced ~5 or ~10 stays literal.
        self.assertEqual(r["single"][0]["type"], "sub")
        self.assertEqual(
            r["single"][0]["children"],
            [{"type": "text", "text": "approx"}])
        self.assertIn("~5 or ~10 min",
                      "".join(t.get("text", "")
                              for t in r["single"]))
        for key in ("unclosed", "spaced"):
            self.assertTrue(
                all(t["type"] == "text" for t in r[key]),
                key + " stays literal: " + json.dumps(r[key]))
        self.assertTrue(
            all(t["type"] == "text" for t in r["escaped"]),
            "escaped tildes stay literal")
        self.assertIn("~~struck~~",
                      "".join(t.get("text", "")
                              for t in r["escaped"]))
        self.assertEqual(r["codeFirst"][1],
                         {"type": "code", "text": "~~not struck~~"})
        items = r["tasks"][0]["items"]
        self.assertEqual(
            [(i.get("task"), i.get("checked"), i["text"])
             for i in items],
            [(True, False, "todo"),
             (True, True, "done"),
             (True, True, "Done too"),
             (None, None, "plain"),
             (None, None, "[ ]"),
             (None, None, "[] no"),
             (None, None, "[y] no"),
             (True, False, "**bold** task\ncontinued")])
        oitems = r["orderedTask"][0]["items"]
        self.assertEqual(
            [(i.get("task"), i.get("checked"), i["text"])
             for i in oitems],
            [(True, False, "first"), (True, True, "second")])
        self.assertEqual(r["paraTask"][0]["type"], "paragraph")
        self.assertEqual(r["paraTask"][0]["text"],
                         "[ ] not a list")

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn('t.type === "del"', source)
            self.assertIn(
                't.type === "del" ? "s" : t.type', source)
            self.assertIn("prefix + t.type", source)
            self.assertIn("item.task", source)
            self.assertIn('prefix + "task"', source)
            self.assertIn('prefix + "task-box"', source)
            self.assertIn('prefix + "task-done"', source)
            self.assertIn("cb.disabled = true", source)
            self.assertIn("cb.checked = !!item.checked", source)
            self.assertIn('"Done"', source)
            self.assertIn('"Not done"', source)
        self.assertIn(".chat-rich-task", CSS)
        self.assertIn(".chat-rich-task-box", CSS)
        self.assertIn(".chat-rich-task-done", CSS)
        self.assertIn(".richtask", CONSOLE)
        self.assertIn(".richtask-box", CONSOLE)
        self.assertIn(".richtask-done", CONSOLE)


if __name__ == "__main__":
    unittest.main()
