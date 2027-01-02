"""Devon web reduced motion (audit80).

Before: every jump in both UIs -- search-current,
deep-link, panel/thread/message jumps -- animated a
smooth scroll (46 hard-coded behavior:"smooth" sites),
and neither UI ever asked the operating system about
reduced motion. A user who set "reduce motion" for
vestibular reasons still got a long animated glide on
every jump, and it made every jump slower to land.

After: pure identical motion block in both UIs. The
plan names "auto" (instant) when reduced motion is
asked for and "smooth" otherwise; junk never counts
as a request. jumpBehavior() reads the live media
query at jump time, so toggling the OS setting takes
effect without a reload, and every jump site asks it
instead of hard-coding smooth.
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


class MotionTests(unittest.TestCase):
    def test_plan_pure(self):
        blocks = [
            _slice(JS, "/* motion:start",
                   "/* motion:end */"),
            _slice(PY, "/* motion:start",
                   "/* motion:end */"),
        ]
        self.assertEqual(blocks[0], blocks[1])
        script = blocks[0] + """
console.log(JSON.stringify({
  reduced: scrollMotionPlan(true),
  notReduced: scrollMotionPlan(false),
  junkNull: scrollMotionPlan(null),
  junkStr: scrollMotionPlan("reduce"),
  junkNum: scrollMotionPlan(1),
  junkObj: scrollMotionPlan({}),
  noWindow: jumpBehavior()
}));
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        self.assertEqual(r["reduced"], "auto")
        for key in ("notReduced", "junkNull", "junkStr",
                    "junkNum", "junkObj", "noWindow"):
            self.assertEqual(r[key], "smooth", key)

    def test_wiring_both_uis(self):
        for source, name in ((JS, "vercel"),
                             (PY, "console")):
            # No jump hard-codes smooth any more.
            self.assertNotIn('behavior: "smooth"',
                             source, name)
            self.assertNotIn('behavior:"smooth"',
                             source, name)
            # Jumps ask the live media query instead.
            self.assertIn("jumpBehavior()", source, name)
            self.assertIn(
                "(prefers-reduced-motion: reduce)",
                source, name)
        # Every former smooth site now asks: 23 each.
        self.assertEqual(
            JS.count("behavior: jumpBehavior()"), 23)
        self.assertEqual(
            PY.count("behavior:jumpBehavior()")
            + PY.count("behavior: jumpBehavior()"), 23)


if __name__ == "__main__":
    unittest.main()
