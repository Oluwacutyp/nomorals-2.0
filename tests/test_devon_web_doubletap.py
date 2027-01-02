"""Devon web double-tap heart: react with a thumb, not a hunt.

Before: reacting meant finding the small emoji bar under a
message and tapping the exact heart; neither UI had any
double-tap gesture (0 dblclick/tap handlers), though
double-tap-to-heart is the standard phone chat gesture.

After: double-tapping a message with touch or pen toggles
the heart reaction through the same setReaction path the
emoji bar uses (heart on, heart again off, another emoji
replaced). Single taps, slow taps, far-apart taps, mouse
double-clicks (word selection), drags and junk never
trigger it; controls and media inside the bubble keep
their own taps.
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
class DoubleTapTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* double-tap:start.*?"
            r"/\* double-tap:end \*/", source, re.S)
        self.assertIsNotNone(match, "double-tap pure block missing")
        return match.group(0)

    def test_pure_logic_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure double-tap block must be identical")
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {doubleTapPlan};")();
  const p = f.doubleTapPlan;
  const first = p(null, 1000, 50, 60, "touch");
  const second = p(first.next, 1250, 58, 66, "touch");
  const third = p(second.next, 1400, 58, 66, "touch");
  return {
    first: first, second: second, third: third,
    slow: p({t: 1000, x: 50, y: 60}, 1600, 52, 62, "touch"),
    far: p({t: 1000, x: 50, y: 60}, 1200, 150, 60, "pen"),
    mouse: p({t: 1000, x: 50, y: 60}, 1200, 52, 62, "mouse"),
    back: p({t: 1000, x: 50, y: 60}, 900, 52, 62, "touch"),
    junk: [p(null, "x", 0, 0, "touch"),
           p({t: "x", x: 0, y: 0}, 100, 0, 0, "touch"),
           p(null, 100, NaN, 0, "touch"),
           p(null, 100, 0, 0, null),
           p("junk", 100, 0, 0, "touch")],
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
        self.assertEqual(r["first"]["commit"], False)
        self.assertEqual(r["first"]["next"],
                         {"t": 1000, "x": 50, "y": 60})
        self.assertEqual(r["second"]["commit"], True)
        self.assertIsNone(r["second"]["next"],
                          "commit consumes the pair")
        self.assertEqual(r["third"]["commit"], False,
                          "third tap starts a fresh pair")
        for key in ("slow", "far", "mouse", "back"):
            self.assertEqual(r[key]["commit"], False, key)
        for junk in r["junk"]:
            self.assertEqual(junk["commit"], False)

    def test_wiring_both_uis(self):
        # Vercel UI: gesture on text + media bubbles, heart
        # through the same setReaction/nextReaction path.
        self.assertIn("attachDoubleTapHeart", JS)
        self.assertGreaterEqual(
            JS.count("attachDoubleTapHeart(bubble,"), 2)
        self.assertIn("doubleTapPlan(", JS)
        self.assertIn('nextReaction(', JS)
        # Console UI: same gesture on text + media rows.
        self.assertIn("attachDoubleTapHeart", CONSOLE)
        self.assertGreaterEqual(
            CONSOLE.count("attachDoubleTapHeart(d,"), 2)
        self.assertIn("doubleTapPlan(", CONSOLE)


if __name__ == "__main__":
    unittest.main()
