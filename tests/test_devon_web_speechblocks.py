"""Devon web read-aloud block furniture.

Before: a table inside a quote or alert spoke its
separator row (", A, B, ---, ---, 1, 2,"), a quoted
rule and quoted setext underline spoke raw, task
items lost their checked state ("todo item. done
item"), ordered items lost their numbers, a
definition list spoke its colon ("Term. : the
definition"), table rows gained leading/trailing
commas, and a pipe in ordinary prose became a
comma ("a || b" -> "a, b").

After: speech strips block furniture the way render
shows it, in containers too: separators, rules and
setext underlines never speak, tasks speak
Checked/Unchecked, ordered items keep their
number, definition colons drop, table cells join
with commas only inside a real table, and prose
pipes stay pipes. Spoiler-hidden table cells stay
hidden.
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
class SpeechBlocksTests(unittest.TestCase):
    def test_speech_blocks_both_uis(self):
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
        self.assertEqual(
            _grab(JS, "function readAloudSpeechText",
                  "\n}\n"),
            _grab(CONSOLE, "function readAloudSpeechText",
                  "\n}\n"),
            "read-aloud must be identical")
        script = r"""
const blocks = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    "\nfunction stampParts() { return null; }" +
    ";return {readAloudSpeechText};")();
  const cases = {
    qTable: "> | A | B |\n> |---|---|\n> | 1 | 2 |",
    alertTable: "> [!NOTE]\n> | A |\n> |---|\n> | 1 |",
    nestedQTable: "> > | A |\n> > |---|\n> > | 1 |",
    qHr: "> before\n>\n> ---\n>\n> after",
    qSetext: "> Big Title\n> ===\n>\n> body",
    task: "- [ ] todo item\n- [x] done item\n" +
      "- [X] also done",
    ordTask: "1. [x] done\n2. [ ] open",
    nestedTask: "- outer\n  - [x] inner done\n" +
      "  - [ ] inner open",
    alertTask: "> [!TIP]\n> - [x] done tip",
    ordered: "3. third first\n4. fourth",
    orderedParen: "1) one\n2) two",
    deflist: "Term\n: the definition\n\n" +
      "Other term\n: first def\n: second def",
    qDeflist: "> Term\n> : quoted definition",
    tablePlain: "| A | B |\n|---|---|\n| 1 | 2 |",
    tableNoEdge: "A | B\n---|---\n1 | 2",
    tableSpoiler: "| A |\n|---|\n" +
      "| ||secret words|| |",
    tableEscPipe: "| A |\n|---|\n| a \\| b |",
    prosePipe: "a || b or c | d",
    colonLine: "note:\n:30 seconds later",
    orphanDef: ": orphan definition",
    taskSpoiler: "||- [x] hidden task|| shown",
    listTable: "- item\n\n  | A |\n  |---|\n  | 1 |",
    detailsTable: "<details><summary>Data</summary>\n\n" +
      "| A |\n|---|\n| 1 |\n\n</details>"
  };
  const o = {};
  Object.keys(cases).forEach(function (k) {
    o[k] = f.readAloudSpeechText(cases[k]);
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
        self.assertEqual(o["qTable"], "A, B. 1, 2")
        self.assertEqual(o["alertTable"], "Note. A. 1")
        self.assertEqual(o["nestedQTable"], "A. 1")
        self.assertEqual(o["qHr"], "before. after")
        self.assertEqual(o["qSetext"], "Big Title. body")
        self.assertEqual(
            o["task"],
            "Unchecked: todo item. Checked: done item. "
            "Checked: also done")
        self.assertEqual(
            o["ordTask"],
            "1. Checked: done. 2. Unchecked: open")
        self.assertEqual(
            o["nestedTask"],
            "outer. Checked: inner done. "
            "Unchecked: inner open")
        self.assertEqual(o["alertTask"],
                         "Tip. Checked: done tip")
        self.assertEqual(o["ordered"],
                         "3. third first. 4. fourth")
        self.assertEqual(o["orderedParen"],
                         "1. one. 2. two")
        self.assertEqual(
            o["deflist"],
            "Term. the definition. Other term. "
            "first def. second def")
        self.assertEqual(o["qDeflist"],
                         "Term. quoted definition")
        self.assertEqual(o["tablePlain"], "A, B. 1, 2")
        self.assertEqual(o["tableNoEdge"], "A, B. 1, 2")
        self.assertEqual(o["tableSpoiler"],
                         "A. Spoiler hidden.")
        self.assertNotIn("secret", o["tableSpoiler"])
        self.assertEqual(o["tableEscPipe"], "A. a | b")
        self.assertEqual(o["prosePipe"],
                         "a || b or c | d")
        self.assertEqual(o["colonLine"],
                         "note. :30 seconds later")
        self.assertEqual(o["orphanDef"],
                         ": orphan definition")
        self.assertEqual(o["taskSpoiler"],
                         "Spoiler hidden. shown")
        self.assertNotIn("hidden task",
                         o["taskSpoiler"])
        self.assertEqual(o["listTable"], "item. A. 1")
        self.assertEqual(o["detailsTable"],
                         "Data. A. 1.")


if __name__ == "__main__":
    unittest.main()
