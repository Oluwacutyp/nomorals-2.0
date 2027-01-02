"""Devon web character-cap counter (audit77).

Before: neither UI showed how close the composer or an
edit box was to the 20000-character cap. Pasting a long
text discovered the cap only at Send/Save refusal (or a
draft note saying only the first 20000 are kept), with
no count of how much to shorten by.

After: pure identical charcap block in both UIs. From
18000 characters a live counter names the count against
the cap; over the cap it names the exact overage.
Below that it stays silent; junk never shows a counter.
Composer (typing and programmatic writes) and edit
boxes both carry it.
"""
import json
import pathlib
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
PY = (ROOT / "nomorals/social/chat/web.py").read_text()
HTML = (ROOT / "web/vercel/index.html").read_text()


def _slice(source, start, end):
    i = source.index(start)
    j = source.index(end, i)
    return source[i:j]


class CharCapTests(unittest.TestCase):
    def test_plan_pure(self):
        blocks = [
            _slice(JS, "/* charcap:start",
                   "/* charcap:end */"),
            _slice(PY, "/* charcap:start",
                   "/* charcap:end */"),
        ]
        self.assertEqual(blocks[0], blocks[1])
        script = blocks[0] + """
console.log(JSON.stringify({
  empty: charCapPlan(""),
  short: charCapPlan("hello"),
  below: charCapPlan("x".repeat(17999)),
  atWarn: charCapPlan("x".repeat(18000)),
  near: charCapPlan("x".repeat(19500)),
  atCap: charCapPlan("x".repeat(20000)),
  over: charCapPlan("x".repeat(20500)),
  junkNull: charCapPlan(null),
  junkNum: charCapPlan(42),
  junkObj: charCapPlan({})
}));
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        for key in ("empty", "short", "below",
                    "junkNull", "junkNum", "junkObj"):
            self.assertEqual(r[key]["show"], False, key)
            self.assertEqual(r[key]["label"], "", key)
        self.assertTrue(r["atWarn"]["show"])
        self.assertIn("18,000", r["atWarn"]["label"])
        self.assertIn("20,000", r["atWarn"]["label"])
        self.assertIn("2,000 left", r["atWarn"]["label"])
        self.assertIn("500 left", r["near"]["label"])
        self.assertIn("0 left", r["atCap"]["label"])
        self.assertTrue(r["over"]["over"])
        self.assertIn("500 over", r["over"]["label"])
        self.assertFalse(r["near"]["over"])

    def test_wiring_both_uis(self):
        # composer counter element in both UIs
        self.assertIn('id="chat-char-count"', HTML)
        self.assertIn('id="charcount"', PY)
        for source, name in ((JS, "vercel"),
                             (PY, "console")):
            # counter refreshes on typing and on
            # programmatic composer writes, and edit
            # boxes carry their own counter
            self.assertTrue(
                "charCapPlan(" in source, name)
            self.assertTrue(
                "refreshCharCount" in source, name)
            self.assertTrue(
                "edit-char-count" in source or
                "editcharcount" in source, name)


if __name__ == "__main__":
    unittest.main()
