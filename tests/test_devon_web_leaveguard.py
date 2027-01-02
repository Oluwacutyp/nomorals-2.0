"""Devon web leave guard (audit74).

Before: neither UI had a beforeunload guard. The composer
draft is saved (and restored with a notice naming picked
attachments), but unsaved edit-box words, a recording in
progress, a recorded-but-unsent voice note, and a draft
whose storage was refused exist only in the page -- a
reload or tab close destroyed them silently, with no
chance to stay. The restored-draft notice even told the
user to "attach them again", which a lost voice recording
cannot be.

After: both UIs ask before leaving only when something
unsaved would actually be lost (unsaved edits, recording,
recorded note, storage-refused draft). A saved draft,
picked files named in it, and junk state never warn.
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


class LeaveGuardTests(unittest.TestCase):
    def test_plan_pure(self):
        blocks = [
            _slice(JS, "/* leaveguard:start",
                   "/* leaveguard:end */"),
            _slice(PY, "/* leaveguard:start",
                   "/* leaveguard:end */"),
        ]
        self.assertEqual(blocks[0], blocks[1])
        script = blocks[0] + """
var clean = {unsavedEdits: 0, recording: false,
  recorded: false, draftUnsaved: false};
function plan(patch) {
  return leaveGuardPlan(Object.assign({}, clean,
    patch || {}));
}
console.log(JSON.stringify({
  clean: plan(),
  edits: plan({unsavedEdits: 2}),
  oneEdit: plan({unsavedEdits: 1}),
  recording: plan({recording: true}),
  recorded: plan({recorded: true}),
  draft: plan({draftUnsaved: true}),
  all: plan({unsavedEdits: 3, recording: true,
    recorded: true, draftUnsaved: true}),
  nullState: leaveGuardPlan(null),
  junkState: leaveGuardPlan("banana"),
  truthyJunk: plan({recording: "yes",
    recorded: 1, draftUnsaved: "true"}),
  junkEdits: plan({unsavedEdits: "2"}),
  negEdits: plan({unsavedEdits: -1}),
  fracEdits: plan({unsavedEdits: 1.5}),
  nanEdits: plan({unsavedEdits: NaN})
}));
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        self.assertEqual(r["clean"],
                         {"warn": False, "reasons": []})
        self.assertEqual(r["edits"]["warn"], True)
        self.assertEqual(r["edits"]["reasons"],
                         ["2 unsaved edits"])
        self.assertEqual(r["oneEdit"]["reasons"],
                         ["1 unsaved edit"])
        self.assertEqual(r["recording"]["reasons"],
                         ["a voice recording in progress"])
        self.assertEqual(r["recorded"]["reasons"],
                         ["a recorded voice note not sent yet"])
        self.assertEqual(r["draft"]["reasons"],
                         ["a draft this browser could not save"])
        self.assertEqual(r["all"]["warn"], True)
        self.assertEqual(len(r["all"]["reasons"]), 4)
        for key in ("nullState", "junkState", "truthyJunk",
                    "junkEdits", "negEdits", "fracEdits",
                    "nanEdits"):
            self.assertEqual(r[key],
                             {"warn": False, "reasons": []},
                             key)

    def test_wiring_both_uis(self):
        for source, name in ((JS, "vercel"), (PY, "console")):
            self.assertIn("beforeunload", source, name)
            self.assertIn("leaveGuardPlan(", source, name)
            # gathers the real unsaved state, not a guess
            self.assertIn("clearUnsavedEditBoxes()",
                          source, name)
            self.assertIn("clearLiveComposerState()",
                          source, name)
            self.assertIn("draftStorageRefused", source,
                          name)
            # browser prompt only when the plan warns
            self.assertIn("preventDefault()", source, name)


if __name__ == "__main__":
    unittest.main()
