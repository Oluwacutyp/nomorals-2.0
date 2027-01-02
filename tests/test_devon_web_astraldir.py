"""Devon web astral-script text direction (audit96).

Before: textDirPlan scanned UTF-16 code units with
charCodeAt and textDirStrong knew only BMP ranges,
so every script beyond the BMP was invisible to
direction detection. An Adlam or Hanifi Rohingya
message named no direction of its own -- whatever
strong character followed decided, so Adlam words
before English rendered left-to-right and pure
Adlam/Hanifi/Old Hungarian/Yezidi text never
flipped at all. The mirror held too: Deseret words
before Arabic flipped right-to-left.

After: the scan walks code points and the strong
table names the astral right-to-left scripts
(Adlam, Hanifi Rohingya, Old Hungarian, Yezidi,
Sogdian, Old Uyghur, Phoenician and kin, Arabic
mathematical alphabetic) and astral left-to-right
scripts (Deseret, Osage, Linear A/B, CJK ext and
kin). Emoji and Adlam digits stay neutral.
"""
import json
import pathlib
import re
import shutil
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
PY = (ROOT / "nomorals/social/chat/web.py").read_text()


def _grab(source, start, end):
    match = re.search(re.escape(start) + r".*?" +
                      re.escape(end), source, re.S)
    assert match, start
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class AstralDirTests(unittest.TestCase):
    def test_block_identical_both_uis(self):
        blocks = [
            _grab(JS, "/* textdir:start", "/* textdir:end */"),
            _grab(PY, "/* textdir:start", "/* textdir:end */"),
        ]
        self.assertEqual(blocks[0], blocks[1],
                         "textdir block must be identical")
        self.assertIn("text.codePointAt(i)", blocks[0])
        self.assertNotIn("charCodeAt", blocks[0])

    def test_astral_direction_both_uis(self):
        sources = [_grab(s, "/* textdir:start",
                         "/* textdir:end */")
                   for s in (JS, PY)]
        script = r"""
const sources = JSON.parse(process.argv[1]);
const cases = {
  adlam_pure: "\u{1E900}\u{1E901}\u{1E902}",
  adlam_then_english: "\u{1E900}\u{1E901} hello",
  hanifi: "\u{10D00}\u{10D01} hello",
  old_hungarian: "\u{10C80}\u{10C81}",
  yezidi: "\u{10E80}\u{10E81}",
  sogdian: "\u{10F30}\u{10F31}",
  phoenician: "\u{10900}\u{10901}",
  arabic_math: "\u{1EE00}\u{1EE01}",
  deseret_then_arabic: "\u{10400}\u{10401} \u0633\u0644\u0627\u0645",
  osage: "\u{104B0}\u{104B1}",
  cjk_ext_then_arabic: "\u{20000}\u{20001} \u0633",
  emoji_then_adlam: "\u{1F600} \u{1E900}",
  emoji_only: "\u{1F600}\u{1F601} !?",
  adlam_digits_only: "\u{1E950}\u{1E951}",
  arabic_still_rtl: "\u0633\u0644\u0627\u0645",
  english_still_ltr: "hello \u0633",
  digits_only: "123 !?",
  framed_adlam: null
};
const out = sources.map(function (src) {
  const textDirPlan = new Function(src +
    "; return textDirPlan;")();
  const framedDirPlan = new Function(src +
    "; return framedDirPlan;")();
  const got = {};
  for (const k of Object.keys(cases)) {
    got[k] = cases[k] === null
      ? framedDirPlan("\u{1E900}\u{1E901}", "Saved: ")
      : textDirPlan(cases[k]);
  }
  return got;
});
console.log(JSON.stringify(out));
"""
        r = subprocess.run(
            ["node", "-e", script, json.dumps(sources)],
            capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        want = {
            "adlam_pure": "rtl",
            "adlam_then_english": "rtl",
            "hanifi": "rtl",
            "old_hungarian": "rtl",
            "yezidi": "rtl",
            "sogdian": "rtl",
            "phoenician": "rtl",
            "arabic_math": "rtl",
            "deseret_then_arabic": "ltr",
            "osage": "ltr",
            "cjk_ext_then_arabic": "ltr",
            "emoji_then_adlam": "rtl",
            "emoji_only": "",
            "adlam_digits_only": "",
            "arabic_still_rtl": "rtl",
            "english_still_ltr": "ltr",
            "digits_only": "",
            "framed_adlam": "rtl",
        }
        for got in json.loads(r.stdout):
            self.assertEqual(got, want)


if __name__ == "__main__":
    unittest.main()
