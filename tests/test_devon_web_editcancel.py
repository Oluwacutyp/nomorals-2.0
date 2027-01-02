"""Devon web edit-cancel discard confirmation (audit76).

Before: in both UIs the edit box's Cancel button sat
beside Save edit and discarded unsaved words on one
click -- no confirmation, no undo, words kept nowhere.
Every neighbouring loss door names the fate first
(delete message, clear local/everywhere, pending
cancel, voice discard, reminder cancel, leave guard);
edit Cancel was the one silent discard left. A misclick
after rewriting a long message lost the rewrite.

After: pure identical editcancel block in both UIs.
Cancel with words differing from the base the box
opened on (or last saved) confirms first, naming the
fate; unchanged words cancel silently as before.
Junk never confirms and never blocks the cancel.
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


class EditCancelTests(unittest.TestCase):
    def test_plan_pure(self):
        blocks = [
            _slice(JS, "/* editcancel:start",
                   "/* editcancel:end */"),
            _slice(PY, "/* editcancel:start",
                   "/* editcancel:end */"),
        ]
        self.assertEqual(blocks[0], blocks[1])
        script = blocks[0] + """
console.log(JSON.stringify({
  same: editCancelPlan("hello", "hello"),
  changed: editCancelPlan("hello world", "hello"),
  emptied: editCancelPlan("", "hello"),
  whitespace: editCancelPlan("hello ", "hello"),
  bothEmpty: editCancelPlan("", ""),
  junkText: editCancelPlan(null, "hello"),
  junkBase: editCancelPlan("hello", null),
  junkBoth: editCancelPlan(42, {}),
  undef: editCancelPlan(undefined, undefined)
}));
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        # unchanged words: cancel silently, as before
        self.assertEqual(r["same"],
                         {"changed": False, "confirm": ""})
        self.assertEqual(r["bothEmpty"],
                         {"changed": False, "confirm": ""})
        # any real difference names the fate first;
        # save sends the box verbatim, so even a
        # trailing space is an unsaved change
        for key in ("changed", "emptied", "whitespace"):
            self.assertTrue(r[key]["changed"], key)
            self.assertIn("unsaved edit",
                          r[key]["confirm"], key)
            self.assertIn("original message",
                          r[key]["confirm"], key)
        # junk never confirms, never blocks the cancel
        for key in ("junkText", "junkBase", "junkBoth",
                    "undef"):
            self.assertEqual(
                r[key], {"changed": False, "confirm": ""},
                key)

    def test_wiring_both_uis(self):
        for source, name in ((JS, "vercel"),
                             (PY, "console")):
            # cancel consults the pure plan against the
            # box's base and confirms before discarding
            self.assertTrue(
                "editCancelPlan(box.value" in source, name)
            self.assertTrue(
                "confirm(plan.confirm)" in source or
                "confirm(cancelPlan.confirm)" in source,
                name)
            # the old silent one-click discard is gone
            self.assertFalse(
                "cancel.addEventListener(\"click\", done)"
                in source, name)
            self.assertFalse(
                "cancel.onclick=done;" in source, name)


if __name__ == "__main__":
    unittest.main()
