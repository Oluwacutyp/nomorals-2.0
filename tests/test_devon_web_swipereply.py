"""Devon web swipe-to-reply: quote with a thumb, not a hunt.

Before: replying meant finding the small Reply button under a
message; neither UI had any touch gesture (0 pointer/touch
handlers), though swipe-right-to-reply is the standard chat
gesture on phones.

After: swiping a message right with touch or pen drags it
with the finger (capped), and releasing past the threshold
opens the same reply quote the Reply button opens. Mouse
drags (text selection), vertical scrolls, leftward swipes,
taps and junk never trigger it; controls inside the bubble
keep their own taps.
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
class SwipeReplyTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* swipe-reply:start.*?"
            r"/\* swipe-reply:end \*/", source, re.S)
        self.assertIsNotNone(match, "swipe pure block missing")
        return match.group(0)

    def test_pure_logic_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure swipe block must be identical")
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {swipeReplyPlan};")();
  const p = f.swipeReplyPlan;
  return {
    tap: p(0, 0, "touch"),
    short: p(30, 4, "touch"),
    commit: p(56, 10, "touch"),
    far: p(200, 20, "pen"),
    left: p(-80, 0, "touch"),
    scroll: p(70, 90, "touch"),
    mouse: p(90, 0, "mouse"),
    junk: [p(null, 0, "touch"), p(90, "x", "touch"),
           p(NaN, 0, "touch"), p(90, 0, null),
           p(Infinity, 0, "touch")],
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1],
                         "both UIs plan identically")
        r = results[0]
        self.assertEqual(r["tap"], {"offset": 0, "commit": False})
        self.assertEqual(r["short"],
                         {"offset": 30, "commit": False})
        self.assertEqual(r["commit"],
                         {"offset": 56, "commit": True})
        self.assertEqual(r["far"], {"offset": 72, "commit": True})
        for key in ("left", "scroll", "mouse"):
            self.assertEqual(r[key],
                             {"offset": 0, "commit": False}, key)
        for junk in r["junk"]:
            self.assertEqual(junk, {"offset": 0, "commit": False})

    def test_wiring_both_uis(self):
        # Vercel UI: gesture wiring on text + media bubbles,
        # vertical scroll kept by touch-action.
        self.assertIn("attachSwipeReply", JS)
        self.assertGreaterEqual(
            JS.count("attachSwipeReply(bubble,"), 2)
        self.assertIn("swipeReplyPlan(", JS)
        self.assertIn("pointerdown", JS)
        self.assertIn("pointercancel", JS)
        self.assertIn("touch-action: pan-y", CSS)
        # Console UI: same gesture on text + media rows.
        self.assertIn("attachSwipeReply", CONSOLE)
        self.assertGreaterEqual(
            CONSOLE.count("attachSwipeReply(d,"), 2)
        self.assertIn("swipeReplyPlan(", CONSOLE)
        self.assertIn("pointerdown", CONSOLE)
        self.assertIn("pointercancel", CONSOLE)
        self.assertIn("touch-action:pan-y", CONSOLE)


if __name__ == "__main__":
    unittest.main()
