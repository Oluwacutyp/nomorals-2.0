"""Devon web delete-flow focus (audit86).

Before: deleting your own message dropped keyboard
focus to the page body. The Delete button was disabled
in flight (disabling the focused button drops focus),
the rebuild replaced the entry with a wordless
tombstone, and entryFocusPlan deliberately invents no
focus for a deleted entry -- so a keyboard user who
deleted deep in the transcript tabbed from the top to
get back, and a failed delete left focus on the body
even though the button came back.

After: pure identical deletefocus block in both UIs.
deleteNeighbourKey picks the next surviving entry's
first action key (else the previous one's);
deleteFocusPlan lands focus there (else the composer)
only when Delete held focus and focus is now on the
body -- focus the user moved during the flight is
never stolen, and junk never moves focus. A failed
delete returns focus to the re-enabled Delete button.
Remote deletes keep entryFocusPlan's no-invented-focus
rule untouched.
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


class DeleteFocusTests(unittest.TestCase):
    def test_plan_pure(self):
        blocks = [
            _slice(JS, "/* deletefocus:start",
                   "/* deletefocus:end */"),
            _slice(PY, "/* deletefocus:start",
                   "/* deletefocus:end */"),
        ]
        self.assertEqual(blocks[0], blocks[1])
        entry = _slice(JS, "/* entryfocus:start",
                       "/* entryfocus:end */")
        script = entry + blocks[0] + """
var entries = [{id: "a"}, {id: "b", deleted: true},
               {id: "c"}, {id: "d"}];
var keys = ["a|reply", "a|copy", "c|reply", "d|pin"];
console.log(JSON.stringify({
  next: deleteNeighbourKey("b", entries, keys),
  prevOnly: deleteNeighbourKey("d",
    [{id: "a"}, {id: "d", deleted: true}],
    ["a|reply"]),
  none: deleteNeighbourKey("b",
    [{id: "b", deleted: true}], []),
  junkId: deleteNeighbourKey("b|delete", entries, keys),
  junkKeys: deleteNeighbourKey("b", entries,
    ["c|bogus", "x|reply", 7, null]),
  deleted: deleteFocusPlan("delete", "deleted",
    "body", "c|reply"),
  deletedNoNeighbour: deleteFocusPlan("delete",
    "deleted", "body", null),
  failed: deleteFocusPlan("delete", "failed",
    "body", "c|reply"),
  movedAway: deleteFocusPlan("delete", "deleted",
    "elsewhere", "c|reply"),
  notFocused: deleteFocusPlan("", "deleted",
    "body", "c|reply"),
  junk: deleteFocusPlan("delete", "banana",
    "body", "c|reply"),
  junkNeighbour: deleteFocusPlan("delete", "deleted",
    "body", "not a key")
}));
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        self.assertEqual(r["next"], "c|reply")
        self.assertEqual(r["prevOnly"], "a|reply")
        self.assertEqual(r["none"], None)
        self.assertEqual(r["junkId"], None)
        # forged/unavailable keys never become the target
        self.assertEqual(r["junkKeys"], None)
        self.assertEqual(r["deleted"], "c|reply")
        self.assertEqual(r["deletedNoNeighbour"],
                         "composer")
        self.assertEqual(r["failed"], "delete")
        # focus moved by the user is never stolen;
        # unfocused and junk never move focus
        self.assertEqual(r["movedAway"], "")
        self.assertEqual(r["notFocused"], "")
        self.assertEqual(r["junk"], "")
        self.assertEqual(r["junkNeighbour"], "composer")

    def test_wiring_both_uis(self):
        for source, name in ((JS, "vercel"),
                             (PY, "console")):
            # focus captured before the button disables,
            # plan consulted on both settles
            self.assertIn("deleteFocusPlan(", source, name)
            self.assertIn("deleteNeighbourKey(", source,
                          name)
            self.assertEqual(
                source.count("deleteFocusPlan("), 2, name)


if __name__ == "__main__":
    unittest.main()
