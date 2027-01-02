"""Devon web edit focus-return (audit84).

Before: cancelling or saving an edit removed the edit
box and its Save/Cancel buttons -- whichever held
keyboard focus -- and focus dropped to the page body.
A keyboard user who edited a message deep in the
transcript had to tab from the top of the page to get
back. The entry-focus machinery already survives
rebuilds, but done() destroyed the focused node before
any stash could capture it, so save lost focus too
despite the rebuild that follows.

After: pure identical editfocus block in both UIs.
When the box, Save or Cancel held focus and the edit
ends (cancel, or save that closes the box), focus
returns to that entry's Edit button -- before the
save rebuild, so the entry-focus stash carries it
across. Focus elsewhere is never stolen; junk never
moves focus. A save that keeps the box open is
unchanged (entry-focus already restores Save).
"""
import json
import pathlib
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
PY = (ROOT / "nomorals/social/chat/web.py").read_text()


def _slice(source, start, end):
    i = source.index(start)
    j = source.index(end, i)
    return source[i:j]


class EditFocusTests(unittest.TestCase):
    def test_plan_pure(self):
        blocks = [
            _slice(JS, "/* editfocus:start",
                   "/* editfocus:end */"),
            _slice(PY, "/* editfocus:start",
                   "/* editfocus:end */"),
        ]
        self.assertEqual(blocks[0], blocks[1])
        script = blocks[0] + """
console.log(JSON.stringify({
  cancelBox: editFocusPlan("box", "cancel"),
  cancelSave: editFocusPlan("save", "cancel"),
  cancelCancel: editFocusPlan("cancel", "cancel"),
  saveBox: editFocusPlan("box", "save"),
  saveSave: editFocusPlan("save", "save"),
  saveCancel: editFocusPlan("cancel", "save"),
  elsewhereCancel: editFocusPlan("", "cancel"),
  elsewhereSave: editFocusPlan("other", "save"),
  keepBox: editFocusPlan("save", "keep"),
  junkFocused: editFocusPlan(null, "cancel"),
  junkOutcome: editFocusPlan("box", null),
  junkBoth: editFocusPlan(42, {})
}));
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        # the edit's own controls held focus and are
        # being removed: land back on Edit
        for key in ("cancelBox", "cancelSave",
                    "cancelCancel", "saveBox",
                    "saveSave", "saveCancel"):
            self.assertEqual(r[key], "edit", key)
        # focus elsewhere is never stolen, a kept box
        # keeps its own restore path, junk moves nothing
        for key in ("elsewhereCancel", "elsewhereSave",
                    "keepBox", "junkFocused",
                    "junkOutcome", "junkBoth"):
            self.assertEqual(r[key], "", key)

    def test_wiring_both_uis(self):
        for source, name in ((JS, "vercel"),
                             (PY, "console")):
            # both endings name their outcome to done()
            self.assertTrue(
                'done("cancel")' in source, name)
            self.assertTrue(
                'done("save")' in source, name)
            # done() consults the pure plan and returns
            # focus to the entry's tagged Edit button
            self.assertTrue(
                "editFocusPlan(focused" in source, name)
            self.assertTrue(
                'entryFocusKey(' in source and
                '"edit")' in source, name)
            self.assertTrue(
                "preventScroll" in source, name)
            # the old focus-dropping endings are gone
            self.assertFalse(
                "done();\n    });" in source and
                name == "vercel", name)
            self.assertFalse(
                "else done();" in source, name)


if __name__ == "__main__":
    unittest.main()
