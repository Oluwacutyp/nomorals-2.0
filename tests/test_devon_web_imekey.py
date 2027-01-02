"""Devon web IME composition keys (audit85).

Before: the composer and transcript-search keydown
handlers in both UIs acted on every Enter, Tab, arrow
and Escape with no IME check. For a user composing
Japanese, Chinese or Korean text, the Enter that
confirms a candidate sent the half-composed message
(or completed a slash command), arrows moved the slash
list instead of the candidate window, and Escape
dismissed suggestions / cleared search instead of
cancelling the composition. The global shortcut handler
already stood down during composition; the text-input
handlers did not.

After: pure identical imekey block in both UIs.
imeComposing(isComposing, keyCode) is true only for a
real composition key (isComposing, or the legacy 229
keyCode some IMEs report); junk never guards. Composer,
search and emoji-picker keydown handlers stand down
first when it is true, leaving the key to the IME.
Ordinary keys are untouched.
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


class ImeKeyTests(unittest.TestCase):
    def test_plan_pure(self):
        blocks = [
            _slice(JS, "/* imekey:start",
                   "/* imekey:end */"),
            _slice(PY, "/* imekey:start",
                   "/* imekey:end */"),
        ]
        self.assertEqual(blocks[0], blocks[1])
        script = blocks[0] + """
console.log(JSON.stringify({
  composing: imeComposing(true, 13),
  legacy229: imeComposing(false, 229),
  both: imeComposing(true, 229),
  plainEnter: imeComposing(false, 13),
  plainTab: imeComposing(false, 9),
  noKeyCode: imeComposing(false, undefined),
  truthyJunk: imeComposing("yes", 13),
  string229: imeComposing(false, "229"),
  junkBoth: imeComposing(null, {})
}));
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        # a real composition key belongs to the IME
        for key in ("composing", "legacy229", "both"):
            self.assertEqual(r[key], True, key)
        # ordinary keys and junk never guard
        for key in ("plainEnter", "plainTab",
                    "noKeyCode", "truthyJunk",
                    "string229", "junkBoth"):
            self.assertEqual(r[key], False, key)

    def test_wiring_both_uis(self):
        for source, name in ((JS, "vercel"),
                             (PY, "console")):
            # composer, search, emoji and formatting
            # keydown handlers all consult the pure guard
            self.assertEqual(
                source.count(
                    "imeComposing(ev.isComposing, "
                    "ev.keyCode)"),
                4, name)
        # the old unguarded composer handlers are gone:
        # slash handling no longer runs first
        self.assertFalse(
            'addEventListener("keydown", '
            'function (ev) {\n    var action = '
            'slashKeyAction' in JS, "vercel")
        self.assertFalse(
            'addEventListener("keydown",function(ev){\n'
            'var action=slashKeyAction' in PY, "console")


if __name__ == "__main__":
    unittest.main()
