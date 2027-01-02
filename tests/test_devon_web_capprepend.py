"""Devon web cap after a prepend or a ZWJ.

Before: caps dropped the trailing cluster when
the next character was a modifier, mark, VS,
ZWJ or ZWNJ, and after an Indic linker or
inside a Hangul syllable, but a cap landing
after a prepend character kept the dangling
prepend alone (the character it joins was cut
away), a cap landing after a ZWJ kept the
first member of the joined sequence alone
(the member it joined was cut away), and a
cap before a mark on a prepend-prefixed base
dropped the base but left its prepend
dangling -- in every capped copy, both UIs,
and the server caps.

After: those caps drop the trailing cluster
whole, prepend prefix included; a whole
prepend cluster or ZWJ sequence inside the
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
PREPEND = "\u0600"
PREPEND2 = "\u06dd"
ASTRAL_PREPEND = "\U000110bd"
BASE = "\u0645"
MARK = "\u064b"
MAN = "\U0001f468"
WOMAN = "\U0001f469"
ZWJ = "\u200d"
# attachment_name cap is 200 UTF-16 units;
# prepend/base/mark are one unit each, the
# emoji are two units each.
PREP_SPLIT = "a" * 199 + PREPEND + BASE + "tail"
PREP_CHAIN = "b" * 198 + PREPEND + PREPEND2 \
    + BASE + "tail"
PREP_MARK = "c" * 198 + PREPEND + BASE + MARK \
    + "tail"
ZWJ_SPLIT = "d" * 197 + MAN + ZWJ + WOMAN + "tail"
PREP_0890 = "h" * 199 + "\u0890" + BASE + "tail"
PREP_WHOLE = "e" * 198 + PREPEND + BASE
FAM_WHOLE = "f" * 195 + MAN + ZWJ + WOMAN


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class CapPrependTests(unittest.TestCase):
    def _run(self, script, blocks):
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        return json.loads(result.stdout)

    def test_ui_caps_drop_prepend_and_zwj(self):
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
""" % json.dumps([PREP_SPLIT, PREP_CHAIN,
                  PREP_MARK, ZWJ_SPLIT,
                  PREP_WHOLE, FAM_WHOLE,
                  PREP_0890])
        for ui in self._run(script, blocks):
            self.assertEqual(ui[0], "a" * 199)
            self.assertEqual(ui[1], "b" * 198)
            self.assertEqual(ui[2], "c" * 198)
            self.assertEqual(ui[3], "d" * 197)
            self.assertEqual(
                ui[4], "e" * 198 + PREPEND + BASE)
            self.assertEqual(
                ui[5], "f" * 195 + MAN + ZWJ + WOMAN)
            self.assertEqual(ui[6], "h" * 199)

    def test_server_cap_drops_prepend_and_zwj(self):
        # caption cap 2000 codepoints.
        def cap(text):
            return web_mod._clean_media_descriptor({
                "id": "m1", "kind": "image",
                "name": "x.png",
                "caption": text})["caption"]
        self.assertEqual(
            cap("a" * 1999 + PREPEND + BASE),
            "a" * 1999)
        self.assertEqual(
            cap("b" * 1998 + PREPEND + PREPEND2
                + BASE),
            "b" * 1998)
        self.assertEqual(
            cap("c" * 1999 + ASTRAL_PREPEND + BASE),
            "c" * 1999)
        self.assertEqual(
            cap("d" * 1998 + PREPEND + BASE + MARK),
            "d" * 1998)
        self.assertEqual(
            cap("e" * 1998 + MAN + ZWJ + WOMAN),
            "e" * 1998)
        self.assertEqual(
            cap("f" * 1998 + PREPEND + BASE),
            "f" * 1998 + PREPEND + BASE)
        self.assertEqual(
            cap("g" * 1997 + MAN + ZWJ + WOMAN),
            "g" * 1997 + MAN + ZWJ + WOMAN)


if __name__ == "__main__":
    unittest.main()
