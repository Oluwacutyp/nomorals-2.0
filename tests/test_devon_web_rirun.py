"""Devon web regional-indicator run cap parity.

Before: the UIs' cap guard stripped a lone
regional indicator only when it stood alone.
A cap landing after the third or fifth
indicator of a flag run (two flags straddling
the cap) kept the broken half -- a whole flag
plus a lone indicator stored in attachment
names, labels, search queries and every other
capped copy, both UIs -- while the server
_grapheme_cap already stripped it, so the
same text healed differently per surface.

After: every cap copy strips only the lone
indicator of an odd trailing run; whole flags
inside the cap stand. Landed not live.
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
FLAG = "\U0001F1F3\U0001F1EC"
THREE = "a" * 194 + FLAG + FLAG + "tail"
FIVE = "c" * 190 + FLAG * 3 + "tail"
EVEN = "b" * 192 + FLAG * 2
LONE = "d" * 198 + FLAG + "tail"


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class RiRunCapTests(unittest.TestCase):
    def test_odd_run_lone_indicator_stripped(self):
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
""" % json.dumps([THREE, FIVE, EVEN, LONE])
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        for ui in json.loads(result.stdout):
            self.assertEqual(ui[0],
                             "a" * 194 + FLAG)
            self.assertEqual(ui[1],
                             "c" * 190 + FLAG * 2)
            self.assertEqual(ui[2], EVEN)
            self.assertEqual(ui[3], "d" * 198)

    def test_server_caption_matches_ui(self):
        split = web_mod._clean_media_descriptor({
            "id": "m1", "kind": "image",
            "name": "x.png",
            "caption": "a" * 1997 + FLAG * 2
            + "tail"})
        self.assertEqual(split["caption"],
                         "a" * 1997 + FLAG)
        whole = web_mod._clean_media_descriptor({
            "id": "m1", "kind": "image",
            "name": "x.png",
            "caption": "b" * 1996 + FLAG * 2})
        self.assertEqual(whole["caption"],
                         "b" * 1996 + FLAG * 2)


if __name__ == "__main__":
    unittest.main()
