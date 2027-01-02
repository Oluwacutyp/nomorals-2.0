"""Devon web composer/edit-box autogrow (audit75).

Before: neither UI grew its text boxes. The composer is
rows=2 (console: min-height 48px) and edit boxes are the
default 2 rows, with no height logic anywhere -- a long
draft, a pasted multi-line message, dictation, a restored
draft, or editing a long message meant writing and
re-reading through a 2-line slit, scrolling inside the
box to see your own words.

After: both UIs grow the composer and edit boxes with
their content up to a cap (then scroll inside), shrink
back when words go, and regrow on typing, programmatic
writes (dictation/emoji/restore/send-clear via the
slashComposerWritten hook, slash completion), edit-box
open, and window resize (rewrap). Junk measurements
never resize.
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


class BoxGrowTests(unittest.TestCase):
    def test_plan_pure(self):
        blocks = [
            _slice(JS, "/* boxgrow:start",
                   "/* boxgrow:end */"),
            _slice(PY, "/* boxgrow:start",
                   "/* boxgrow:end */"),
        ]
        self.assertEqual(blocks[0], blocks[1])
        script = blocks[0] + """
console.log(JSON.stringify({
  min: BOX_GROW_MIN, max: BOX_GROW_MAX,
  short: boxGrowPlan(30, 48, 240),
  exactMin: boxGrowPlan(48, 48, 240),
  mid: boxGrowPlan(120, 48, 240),
  frac: boxGrowPlan(120.2, 48, 240),
  exactMax: boxGrowPlan(240, 48, 240),
  over: boxGrowPlan(900, 48, 240),
  zero: boxGrowPlan(0, 48, 240),
  neg: boxGrowPlan(-5, 48, 240),
  nan: boxGrowPlan(NaN, 48, 240),
  inf: boxGrowPlan(Infinity, 48, 240),
  junk: boxGrowPlan("120", 48, 240),
  junkMin: boxGrowPlan(120, "48", 240),
  junkMax: boxGrowPlan(120, 48, null),
  inverted: boxGrowPlan(120, 240, 48),
  nullAll: boxGrowPlan(null, null, null)
}));
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        self.assertEqual(r["min"], 48)
        self.assertEqual(r["max"], 240)
        self.assertEqual(r["short"],
                         {"height": 48, "overflowY": "hidden"})
        self.assertEqual(r["exactMin"],
                         {"height": 48, "overflowY": "hidden"})
        self.assertEqual(r["mid"],
                         {"height": 120, "overflowY": "hidden"})
        self.assertEqual(r["frac"],
                         {"height": 121, "overflowY": "hidden"})
        self.assertEqual(r["exactMax"],
                         {"height": 240, "overflowY": "hidden"})
        self.assertEqual(r["over"],
                         {"height": 240, "overflowY": "auto"})
        for key in ("zero", "neg", "nan", "inf", "junk",
                    "junkMin", "junkMax", "inverted",
                    "nullAll"):
            self.assertIsNone(r[key], key)

    def test_wiring_both_uis(self):
        for source, name in ((JS, "vercel"), (PY, "console")):
            # real measurement, plan applied, junk/hidden
            # boxes left to CSS instead of shrunk
            self.assertTrue("function growBox(box)" in source, name)
            self.assertTrue("boxGrowPlan(" in source, name)
            self.assertTrue("scrollHeight" in source, name)
            # typing grows; programmatic writes grow via
            # the audit69 central hook; slash completion
            # writes outside that hook and grows itself
            self.assertTrue("growComposer()" in source, name)
            # edit boxes grow on open and on typing
            self.assertTrue("growBox(box)" in source, name)
            # rewrap on resize regrows composer + edit boxes
            self.assertTrue('"resize"' in source, name)


if __name__ == "__main__":
    unittest.main()
