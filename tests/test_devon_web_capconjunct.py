"""Devon web cap inside a conjunct/jamo cluster.

Before: caps dropped the trailing cluster when
the next character was a modifier, mark, VS or
ZWJ, but a cap landing after an Indic virama
kept the dead consonant alone (the conjunct it
joined was cut away), a cap after a Hangul
choseong/jungseong or syllable kept the
incomplete syllable, and a cap before a ZWNJ
kept the joined form the ZWNJ would have
broken -- in every capped copy, both UIs, and
the server caps.

After: those caps drop the trailing cluster
whole; a whole conjunct/syllable inside the
cap stands. Landed not live.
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
VIRAMA = "\u094d"
SSA = "\u0937"
CHO = "\u1100"
JUNG = "\u1161"
JONG = "\u11a8"
SYL = "\uac00"
ZWNJ = "\u200c"
MEEM = "\u0645"
# attachment_name cap is 200 UTF-16 units;
# every cluster char here is one unit.
CONJ_SPLIT = "a" * 198 + KA + VIRAMA + SSA + "tail"
CONJ_CHAIN = "b" * 196 + KA + VIRAMA + SSA + VIRAMA + KA
JAMO_SPLIT = "c" * 198 + CHO + JUNG + JONG + "tail"
SYL_SPLIT = "d" * 199 + SYL + JONG + "tail"
ZWNJ_NEXT = "e" * 199 + MEEM + ZWNJ + "tail"
WHOLE = "f" * 197 + KA + VIRAMA + SSA + "tail"


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class CapConjunctTests(unittest.TestCase):
    def _run(self, script, blocks):
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        return json.loads(result.stdout)

    def test_ui_caps_drop_conjunct_and_jamo(self):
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
""" % json.dumps([CONJ_SPLIT, CONJ_CHAIN,
                  JAMO_SPLIT, SYL_SPLIT,
                  ZWNJ_NEXT, WHOLE])
        for ui in self._run(script, blocks):
            self.assertEqual(ui[0], "a" * 198)
            self.assertEqual(ui[1], "b" * 196)
            self.assertEqual(ui[2], "c" * 198)
            self.assertEqual(ui[3], "d" * 199)
            self.assertEqual(ui[4], "e" * 199)
            self.assertEqual(
                ui[5], "f" * 197 + KA + VIRAMA + SSA)

    def test_server_cap_drops_conjunct_and_jamo(self):
        # caption cap 2000 codepoints.
        def cap(text):
            return web_mod._clean_media_descriptor({
                "id": "m1", "kind": "image",
                "name": "x.png",
                "caption": text})["caption"]
        self.assertEqual(
            cap("a" * 1998 + KA + VIRAMA + SSA),
            "a" * 1998)
        self.assertEqual(
            cap("b" * 1996 + KA + VIRAMA + SSA
                + VIRAMA + KA),
            "b" * 1996)
        self.assertEqual(
            cap("c" * 1998 + CHO + JUNG + JONG),
            "c" * 1998)
        self.assertEqual(
            cap("d" * 1999 + SYL + JONG),
            "d" * 1999)
        self.assertEqual(
            cap("e" * 1999 + MEEM + ZWNJ + "x"),
            "e" * 1999)
        self.assertEqual(
            cap("f" * 1997 + KA + VIRAMA + SSA),
            "f" * 1997 + KA + VIRAMA + SSA)


if __name__ == "__main__":
    unittest.main()
