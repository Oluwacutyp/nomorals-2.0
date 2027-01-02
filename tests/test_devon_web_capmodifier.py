"""Devon web cap before a cluster modifier.

Before: caps never split a surrogate pair, flag
or ZWJ sequence, but a cap landing just before
a skin-tone modifier, combining mark, variation
selector or ZWJ kept the altered base alone --
a thumbs-up lost its skin tone, an accented
letter lost its accent, a heart lost its emoji
presentation, a family member stood alone --
in every capped copy, both UIs, and the server
media/quote caps. Read-aloud chunking already
backed off before marks; caps did not.

After: a cap whose next character extends the
trailing cluster drops that cluster whole; a
whole cluster inside the cap stands.
Landed not live.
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
THUMB = "\U0001F44D"
SKIN = "\U0001F3FD"
HEART = "\u2764"
VS16 = "\ufe0f"
ACUTE = "\u0301"
MAN = "\U0001F468"
WOMAN = "\U0001F469"
ZWJ = "\u200d"
# attachment_name cap is 200 UTF-16 units:
# thumb/man = 2, heart/e = 1.
SKIN_SPLIT = "a" * 198 + THUMB + SKIN + "tail"
ACUTE_SPLIT = "b" * 199 + "e" + ACUTE + "tail"
VS_SPLIT = "c" * 199 + HEART + VS16 + "tail"
ZWJ_NEXT = "d" * 198 + MAN + ZWJ + WOMAN
WHOLE = "e" * 196 + THUMB + SKIN + "tail"


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class CapModifierTests(unittest.TestCase):
    def _run(self, script, blocks):
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        return json.loads(result.stdout)

    def test_ui_caps_drop_cluster_before_modifier(self):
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
""" % json.dumps([SKIN_SPLIT, ACUTE_SPLIT,
                  VS_SPLIT, ZWJ_NEXT, WHOLE])
        for ui in self._run(script, blocks):
            self.assertEqual(ui[0], "a" * 198)
            self.assertEqual(ui[1], "b" * 199)
            self.assertEqual(ui[2], "c" * 199)
            self.assertEqual(ui[3], "d" * 198)
            self.assertEqual(ui[4],
                             "e" * 196 + THUMB + SKIN)

    def test_server_cap_drops_cluster_before_modifier(self):
        # caption cap 2000 codepoints.
        skin = web_mod._clean_media_descriptor({
            "id": "m1", "kind": "image",
            "name": "x.png",
            "caption": "a" * 1999 + THUMB + SKIN})
        self.assertEqual(skin["caption"], "a" * 1999)
        acute = web_mod._clean_media_descriptor({
            "id": "m1", "kind": "image",
            "name": "x.png",
            "caption": "b" * 1999 + "e" + ACUTE})
        self.assertEqual(acute["caption"], "b" * 1999)
        whole = web_mod._clean_media_descriptor({
            "id": "m1", "kind": "image",
            "name": "x.png",
            "caption": "c" * 1998 + THUMB + SKIN})
        self.assertEqual(whole["caption"],
                         "c" * 1998 + THUMB + SKIN)


if __name__ == "__main__":
    unittest.main()
