"""Devon web read-aloud chunk cluster backoff.

Before: readAloudChunks backed its hard cut off
surrogate pairs, ZWJ sequences, flag pairs, skin
tones and a narrow mark range, but a cut before
an Indic vowel sign, after a virama, inside a
Hangul jamo syllable, before a tag character
(subdivision flag), before a ZWNJ, after a
prepend character, or before a Hebrew point
split the cluster across two spoken chunks in
both UIs -- a dangling sign or invisible tag
chunk was spoken alone.

After: the cut backs off every grapheme cluster
class the caps honour, so the whole cluster
starts the next chunk; a whole cluster inside
the chunk stands. Landed not live.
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
KA = "\u0915"
VOWEL = "\u093e"
VIRAMA = "\u094d"
SSA = "\u0937"
CHO = "\u1100"
JUNG = "\u1161"
JONG = "\u11a8"
SYL = "\uac00"
MEEM = "\u0645"
ZWNJ = "\u200c"
PREPEND = "\u0600"
ALEPH = "\u05d0"
POINT = "\u05b0"
BLACK_FLAG = "\U0001f3f4"
TAG_G = "\U000e0067"
TAG_B = "\U000e0062"
TAG_CANCEL = "\U000e007f"
RI_A = "\U0001f1e6"
RI_B = "\U0001f1e7"
RI_C = "\U0001f1e8"
# maxLen 40, no spaces: the hard cut lands at 40
# UTF-16 units unless it backs off a cluster.
CASES = [
    "a" * 39 + KA + VOWEL + "b" * 10,
    "a" * 38 + KA + VIRAMA + SSA + "b" * 10,
    "a" * 39 + CHO + JUNG + JONG + "b" * 10,
    "a" * 39 + SYL + JONG + "b" * 10,
    "a" * 38 + BLACK_FLAG + TAG_G + TAG_B
    + TAG_CANCEL + "b" * 10,
    "a" * 39 + MEEM + ZWNJ + "b" * 10,
    "a" * 39 + PREPEND + "b" * 10,
    "a" * 39 + ALEPH + POINT + "b" * 10,
    "a" * 36 + RI_A + RI_B + RI_C + "b" * 10,
    "a" * 37 + KA + VOWEL + "b" * 10,
]


def _extract(source, name):
    match = re.search(
        r"/\* " + name + r":start.*?/\* " + name +
        r":end \*/", source, re.S)
    assert match, name
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class ReadAloudClusterTests(unittest.TestCase):
    def test_chunks_never_split_a_cluster(self):
        self.assertEqual(
            _extract(JS, "read-aloud"),
            _extract(CONSOLE, "read-aloud"),
            "pure read-aloud block must be identical")
        blocks = [
            _extract(source, "message-copy") + "\n"
            + _extract(source, "read-aloud")
            for source in (JS, CONSOLE)]
        script = """
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const vals = %s;
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {chunks: readAloudChunks};")();
  return vals.map(function (v) {
    return f.chunks(v, 40);
  });
});
console.log(JSON.stringify(out));
""" % json.dumps(CASES)
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        for ui in json.loads(result.stdout):
            self.assertEqual(ui[0][0], "a" * 39)
            self.assertTrue(
                ui[0][1].startswith(KA + VOWEL))
            self.assertEqual(ui[1][0], "a" * 38)
            self.assertTrue(ui[1][1].startswith(
                KA + VIRAMA + SSA))
            self.assertEqual(ui[2][0], "a" * 39)
            self.assertTrue(ui[2][1].startswith(
                CHO + JUNG + JONG))
            self.assertEqual(ui[3][0], "a" * 39)
            self.assertTrue(
                ui[3][1].startswith(SYL + JONG))
            self.assertEqual(ui[4][0], "a" * 38)
            self.assertTrue(ui[4][1].startswith(
                BLACK_FLAG + TAG_G + TAG_B
                + TAG_CANCEL))
            self.assertEqual(ui[5][0], "a" * 39)
            self.assertTrue(
                ui[5][1].startswith(MEEM + ZWNJ))
            self.assertEqual(ui[6][0], "a" * 39)
            self.assertTrue(
                ui[6][1].startswith(PREPEND + "b"))
            self.assertEqual(ui[7][0], "a" * 39)
            self.assertTrue(
                ui[7][1].startswith(ALEPH + POINT))
            self.assertEqual(
                ui[8][0], "a" * 36 + RI_A + RI_B)
            self.assertTrue(ui[8][1].startswith(RI_C))
            self.assertEqual(
                ui[9][0],
                "a" * 37 + KA + VOWEL + "b")


if __name__ == "__main__":
    unittest.main()
