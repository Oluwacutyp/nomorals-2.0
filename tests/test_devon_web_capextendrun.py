"""Devon web cap inside an extend run.

Before: caps dropped the trailing cluster
before a modifier, mark, VS, ZWJ or ZWNJ,
after a prepend, ZWJ or ZWNJ, between CR
and LF, before a halfwidth sound mark,
after an Indic linker and inside a Hangul
syllable, but a cap landing inside an
extend run kept the altered base: before
the cancel tag of a subdivision flag (five
tag characters in) it dropped only the
last tag, leaving an incomplete flag;
before a third skin tone it dropped the
two tones and kept the untoned base;
before a mark after a halfwidth sound
mark, a Thai/Lao am, or a ZWNJ it dropped
only that last extend and kept the base
alone. A cap landing before a Thai/Lao
am (U+0E33/U+0EB3, SpacingMark but not
category M) had no trigger at all and
kept the base alone -- in every capped
copy, both UIs, and the server caps.
Read-aloud chunks split before an am.

After: the whole extend run drops with
its base (a ZWNJ at the cap still drops
alone when the next character is ordinary,
so the base stands then); a whole cluster
inside the cap stands; read-aloud backs
its cut off an am. Landed not live.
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
FLAG = "\U0001f3f4"
TAGS = "".join(chr(0xE0000 + ord(c))
               for c in "gbeng")
CANCEL = "\U000e007f"
WOMAN = "\U0001f469"
MAN = "\U0001f468"
SKIN = "\U0001f3fd"
ZWJ = "\u200d"
ZWNJ = "\u200c"
MEEM = "\u0645"
KANA = "\uff76"
VOICED = "\uff9e"
MARK = "\u0301"
THAI = "\u0e01"
THAI_AM = "\u0e33"
LAO = "\u0e81"
LAO_AM = "\u0eb3"
# attachment_name cap is 200 UTF-16 units:
# flag/tags/skin/woman are two units each,
# the rest here one each.
TAG_SPLIT = "a" * 188 + FLAG + TAGS + CANCEL + "t"
TAG_WHOLE = "b" * 186 + FLAG + TAGS + CANCEL
SKIN_SPLIT = "c" * 194 + WOMAN + SKIN + SKIN \
    + SKIN + "t"
SKIN_WHOLE = "d" * 192 + WOMAN + SKIN + SKIN + "xy"
CHAIN_SPLIT = "e" * 185 + MAN + ZWJ + FLAG + TAGS \
    + CANCEL + "t"
VOICED_MARK = "f" * 198 + KANA + VOICED + MARK + "t"
THAI_SPLIT = "g" * 199 + THAI + THAI_AM + "t"
LAO_SPLIT = "h" * 199 + LAO + LAO_AM + "t"
AM_MARK = "i" * 198 + THAI + THAI_AM + MARK + "t"
ZWNJ_MARK = "j" * 198 + MEEM + ZWNJ + MARK + "t"
ZWNJ_TAIL = "k" * 198 + MEEM + ZWNJ + "tail"
# read-aloud maxLen 40 hard cut.
CHUNK_THAI = "a" * 39 + THAI + THAI_AM + "b" * 10
CHUNK_LAO = "a" * 39 + LAO + LAO_AM + "b" * 10


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class CapExtendRunTests(unittest.TestCase):
    def _run(self, script, blocks):
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        return json.loads(result.stdout)

    def test_ui_caps(self):
        blocks = [_extract(source, "pins")
                  for source in (JS, CONSOLE)]
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const vals = %s;
const out = blocks.map(function (block) {
  const p = new Function(block +
    "; return {pin: cleanPin};")();
  const pin = function (name) {
    return p.pin({id: "t-1", role: "you",
      text: "hi", attachment_name: name,
      attachment_kind: "file"})
      .attachment_name;
  };
  return vals.map(pin);
});
console.log(JSON.stringify(out));
""" % json.dumps([TAG_SPLIT, TAG_WHOLE,
                  SKIN_SPLIT, SKIN_WHOLE,
                  CHAIN_SPLIT, VOICED_MARK,
                  THAI_SPLIT, LAO_SPLIT,
                  AM_MARK, ZWNJ_MARK,
                  ZWNJ_TAIL])
        for ui in self._run(script, blocks):
            self.assertEqual(ui[0], "a" * 188)
            self.assertEqual(ui[1], TAG_WHOLE)
            self.assertEqual(ui[2], "c" * 194)
            self.assertEqual(ui[3], SKIN_WHOLE)
            self.assertEqual(ui[4], "e" * 185)
            self.assertEqual(ui[5], "f" * 198)
            self.assertEqual(ui[6], "g" * 199)
            self.assertEqual(ui[7], "h" * 199)
            self.assertEqual(ui[8], "i" * 198)
            self.assertEqual(ui[9], "j" * 198)
            self.assertEqual(
                ui[10], "k" * 198 + MEEM)

    def test_server_cap(self):
        def cap(text):
            return web_mod._clean_media_descriptor({
                "id": "m1", "kind": "image",
                "name": "x.png",
                "caption": text})["caption"]
        # caption cap 2000 codepoints.
        self.assertEqual(
            cap("a" * 1994 + FLAG + TAGS
                + CANCEL + "t"), "a" * 1994)
        self.assertEqual(
            cap("b" * 1993 + FLAG + TAGS
                + CANCEL),
            "b" * 1993 + FLAG + TAGS + CANCEL)
        self.assertEqual(
            cap("c" * 1997 + WOMAN + SKIN
                + SKIN + SKIN + "t"), "c" * 1997)
        self.assertEqual(
            cap("f" * 1998 + KANA + VOICED
                + MARK + "t"), "f" * 1998)
        self.assertEqual(
            cap("g" * 1999 + THAI + THAI_AM
                + "t"), "g" * 1999)
        self.assertEqual(
            cap("h" * 1999 + LAO + LAO_AM
                + "t"), "h" * 1999)
        self.assertEqual(
            cap("i" * 1998 + THAI + THAI_AM
                + MARK + "t"), "i" * 1998)
        self.assertEqual(
            cap("j" * 1998 + MEEM + ZWNJ
                + MARK + "t"), "j" * 1998)
        self.assertEqual(
            cap("k" * 1998 + MEEM + ZWNJ
                + "tail"), "k" * 1998 + MEEM)

    def test_read_aloud_chunks(self):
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
""" % json.dumps([CHUNK_THAI, CHUNK_LAO])
        for ui in self._run(script, blocks):
            self.assertEqual(ui[0][0], "a" * 39)
            self.assertTrue(ui[0][1].startswith(
                THAI + THAI_AM))
            self.assertEqual(ui[1][0], "a" * 39)
            self.assertTrue(ui[1][1].startswith(
                LAO + LAO_AM))


if __name__ == "__main__":
    unittest.main()
