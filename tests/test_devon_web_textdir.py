"""Devon web text direction (audit79).

Before: right-to-left words rendered left-to-right in
both UIs -- Arabic, Hebrew, Urdu or Persian messages,
and typing them in the composer or an edit box, sat
on the wrong side with end punctuation and numbers
at the wrong end. No dir handling existed anywhere.

After: pure identical textdir block in both UIs. The
plan names the direction of the first strong
character, skipping digits, emoji, punctuation and
other neutrals; junk and directionless text name
nothing and never flip a surface. Message bodies,
the composer and edit boxes follow the plan; code
blocks and tables stay left-to-right.
"""
import json
import pathlib
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
PY = (ROOT / "nomorals/social/chat/web.py").read_text()
CSS = (ROOT / "web/vercel/styles.css").read_text()


def _slice(source, start, end):
    i = source.index(start)
    j = source.index(end, i)
    return source[i:j]


class TextDirTests(unittest.TestCase):
    def test_plan_pure(self):
        blocks = [
            _slice(JS, "/* textdir:start",
                   "/* textdir:end */"),
            _slice(PY, "/* textdir:start",
                   "/* textdir:end */"),
        ]
        self.assertEqual(blocks[0], blocks[1])
        script = blocks[0] + """
console.log(JSON.stringify({
  arabic: textDirPlan("\\u0645\\u0631\\u062d\\u0628\\u0627"),
  hebrew: textDirPlan("\\u05e9\\u05dc\\u05d5\\u05dd"),
  urdu: textDirPlan("\\u0627\\u0631\\u062f\\u0648"),
  english: textDirPlan("hello"),
  accented: textDirPlan("\\u00e9t\\u00e9"),
  greek: textDirPlan("\\u03b3\\u03b5\\u03b9\\u03b1"),
  cjk: textDirPlan("\\u4f60\\u597d"),
  emojiFirst: textDirPlan(
    "\\ud83d\\ude00 \\u0645\\u0631\\u062d\\u0628\\u0627"),
  digitsFirst: textDirPlan(
    "123 \\u0645\\u0631\\u062d\\u0628\\u0627"),
  arabicDigitsFirst: textDirPlan(
    "\\u0661\\u0662\\u0663 \\u0645\\u0631\\u062d\\u0628\\u0627"),
  punctFirst: textDirPlan("... hello"),
  mixedLtrFirst: textDirPlan(
    "hi \\u0645\\u0631\\u062d\\u0628\\u0627"),
  rlm: textDirPlan("\\u200f"),
  lrm: textDirPlan("\\u200e"),
  empty: textDirPlan(""),
  digitsOnly: textDirPlan("12345"),
  emojiOnly: textDirPlan("\\ud83d\\ude00"),
  junkNull: textDirPlan(null),
  junkNum: textDirPlan(42),
  junkObj: textDirPlan({})
}));
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        for key in ("arabic", "hebrew", "urdu",
                    "emojiFirst", "digitsFirst",
                    "arabicDigitsFirst", "rlm"):
            self.assertEqual(r[key], "rtl", key)
        for key in ("english", "accented", "greek",
                    "cjk", "punctFirst", "mixedLtrFirst",
                    "lrm"):
            self.assertEqual(r[key], "ltr", key)
        for key in ("empty", "digitsOnly", "emojiOnly",
                    "junkNull", "junkNum", "junkObj"):
            self.assertEqual(r[key], "", key)

    def test_wiring_both_uis(self):
        for source, name in ((JS, "vercel"),
                             (PY, "console")):
            self.assertIn("applyTextDir(", source, name)
            self.assertIn("refreshTextDir(", source, name)
        # Message body follows the plan in both UIs.
        self.assertIn(
            "applyTextDir(body, text)", JS)
        self.assertIn("applyTextDir(body,text)", PY)
        # Code blocks and tables stay left-to-right.
        self.assertIn("direction: ltr", CSS)
        self.assertIn("direction:ltr", PY)


if __name__ == "__main__":
    unittest.main()
