"""Devon web inline edit box vs sync rebuild (audit22).

Before: the inline edit textarea was DOM-only inside the
entry bubble. Every transcript rebuild - any new message,
edit or delete syncing in from another device, Devon
replying - cleared the log and destroyed the open edit
box, silently losing the unsaved words being typed and
the focus/caret with them. The inline player, lightbox,
thread bar and reply bar already follow sync; the edit
box did not.

After: a pure editBoxPlan (both UIs) decides which open
edit boxes survive a rebuild - only own, non-deleted
retained entries keep theirs, with the typed words, the
base they started from, and a changed-elsewhere flag.
The rebuild stashes open boxes before clearing and
reopens them after, restoring focus/caret; a box whose
entry was deleted or cleared is dropped and named in
words when unsaved typing is discarded.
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


@unittest.skipUnless(shutil.which("node"), "node required")
class EditBoxRefreshTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* editbox:start.*?"
            r"/\* editbox:end \*/", source, re.S)
        self.assertIsNotNone(match, "editbox block")
        return match.group(0)

    def test_plan_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {editBoxPlan};")();
  const entries = [
    {id: "e1", role: "you", text: "hello"},
    {id: "e2", role: "you", text: "newer words"},
    {id: "e3", role: "you", deleted: true, text: ""},
    {id: "e4", role: "devon", text: "devon words"},
    {id: "e5", role: "user", text: "legacy role"},
  ];
  const plan = f.editBoxPlan([
    {id: "e1", text: "hello edited", base: "hello"},
    {id: "e2", text: "my draft", base: "old words"},
    {id: "e3", text: "typed", base: "gone soon"},
    {id: "e4", text: "typed", base: "devon words"},
    {id: "e5", text: "legacy edited",
     base: "legacy role", warned: true},
    {id: "gone", text: "typed", base: "was here"},
    {id: "e1", text: "duplicate", base: "hello"},
    {id: "bad id", text: "typed", base: "x"},
    {id: "e1"},
    null,
  ], entries);
  return {
    keepIds: JSON.stringify(plan.keep.map(
      function (k) { return k.id; })) ===
      JSON.stringify(["e1", "e2", "e5"]),
    keepText: plan.keep[0].text === "hello edited" &&
      plan.keep[1].text === "my draft",
    unchangedNotChanged: plan.keep[0].changed === false,
    editedElsewhereChanged:
      plan.keep[1].changed === true &&
      plan.keep[1].base === "old words" &&
      plan.keep[1].current === "newer words" &&
      plan.keep[0].current === "hello",
    warnedKept: plan.keep[2].warned === true &&
      plan.keep[0].warned === false,
    dropIds: JSON.stringify(plan.drop.map(
      function (d) { return d.id; })) ===
      JSON.stringify(["e3", "e4", "gone"]),
    dropReasons: plan.drop[0].reason === "deleted" &&
      plan.drop[1].reason === "gone" &&
      plan.drop[2].reason === "gone",
    dropKeepsWords: plan.drop[0].text === "typed" &&
      plan.drop[0].base === "gone soon",
    emptySaved: JSON.stringify(
      f.editBoxPlan([], entries)) ===
      JSON.stringify({keep: [], drop: []}),
    junkInputs: JSON.stringify(
      f.editBoxPlan(null, null)) ===
      JSON.stringify({keep: [], drop: []}) &&
      f.editBoxPlan(
        [{id: "e1", text: "t", base: "b"}], null)
        .drop.length === 1,
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        for key, value in results[0].items():
            self.assertTrue(value, key)

    def test_wiring_both_uis(self):
        for source, name in ((JS, "web"),
                             (CONSOLE, "console")):
            # Stash before clear, restore after rebuild:
            # defined + called in both UIs, boxes tagged
            # with their entry id.
            self.assertTrue(
                source.count("stashEditBoxes") >= 2, name)
            self.assertTrue(
                source.count("restoreEditBoxes") >= 2, name)
            self.assertTrue(
                "data-edit-id" in source, name)


if __name__ == "__main__":
    unittest.main()
