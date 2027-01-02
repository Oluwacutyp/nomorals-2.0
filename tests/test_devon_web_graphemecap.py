"""Devon web grapheme-cluster cap split.

Before: every string cap dropped a split
surrogate pair's high half, but a cap landing
inside a grapheme cluster kept the broken
half: a flag split at the cap stored a lone
regional indicator, and a ZWJ family split at
the cap stored a dangling zero-width joiner --
in attachment names, labels, search queries
and every other capped copy, both UIs, and
the server media/quote caps. Read-aloud
chunking split the same clusters across
spoken chunks.

After: no cap or chunk boundary leaves a
dangling ZWJ or a lone regional indicator; a
whole flag/family inside the cap stands.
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
FLAG = "\U0001F1F3\U0001F1EC"
RI = "\U0001F1F3"
MAN = "\U0001F468"
WOMAN = "\U0001F469"
ZWJ = "\u200d"
FAMILY = MAN + ZWJ + WOMAN
# attachment_name cap is 200 UTF-16 units:
# flag = 4 units, family = 5 units.
FLAG_SPLIT = "a" * 198 + FLAG + "tail"
FLAG_WHOLE = "b" * 196 + FLAG
FAM_SPLIT = "c" * 197 + FAMILY + "tail"
FAM_WHOLE = "d" * 195 + FAMILY


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class GraphemeCapTests(unittest.TestCase):
    def _run(self, script, blocks):
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        return json.loads(result.stdout)

    def test_caps_and_chunks_never_split_cluster(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join(
                _extract(source, m) for m in (
                    "pins", "read-aloud")))
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const vals = %s;
const out = blocks.map(function (block) {
  const p = new Function(block +
    "; return {pin: cleanPin," +
    " chunks: readAloudChunks};")();
  const pin = function (name) {
    return p.pin({id: "t-1", role: "you",
      text: "hi", attachment_name: name,
      attachment_kind: "file"})
      .attachment_name;
  };
  return {
    flagSplit: pin(vals[0]),
    flagWhole: pin(vals[1]),
    famSplit: pin(vals[2]),
    famWhole: pin(vals[3]),
    flagChunks: p.chunks(
      "a".repeat(238) + vals[4] +
      "b".repeat(50), 240),
    famChunks: p.chunks(
      "c".repeat(237) + vals[5] +
      "d".repeat(50), 240)
  };
});
console.log(JSON.stringify(out));
""" % json.dumps([FLAG_SPLIT, FLAG_WHOLE,
                  FAM_SPLIT, FAM_WHOLE,
                  FLAG, FAMILY])
        for ui in self._run(script, blocks):
            self.assertEqual(ui["flagSplit"],
                             "a" * 198)
            self.assertEqual(ui["flagWhole"],
                             FLAG_WHOLE)
            # consol99: a cap after the ZWJ drops
            # the joined sequence whole rather
            # than keeping the first member alone.
            self.assertEqual(ui["famSplit"],
                             "c" * 197)
            self.assertEqual(ui["famWhole"],
                             FAM_WHOLE)
            self.assertEqual(ui["flagChunks"][0],
                             "a" * 238)
            self.assertTrue(
                ui["flagChunks"][1]
                .startswith(FLAG))
            self.assertFalse(
                ui["famChunks"][0].endswith(ZWJ))
            self.assertFalse(
                ui["famChunks"][1].startswith(ZWJ))
            self.assertIn(FAMILY,
                          ui["famChunks"][1])

    def test_server_media_cap_never_split_cluster(self):
        # caption cap 2000 codepoints: flag = 2.
        split = web_mod._clean_media_descriptor({
            "id": "m1", "kind": "image",
            "name": "x.png",
            "caption": "a" * 1999 + FLAG + "tail"})
        self.assertEqual(split["caption"],
                         "a" * 1999)
        fam = web_mod._clean_media_descriptor({
            "id": "m1", "kind": "image",
            "name": "x.png",
            "caption": "c" * 1998 + FAMILY + "tail"})
        # consol99: cap after the ZWJ drops the
        # joined sequence whole (see above).
        self.assertEqual(fam["caption"],
                         "c" * 1998)
        whole = web_mod._clean_media_descriptor({
            "id": "m1", "kind": "image",
            "name": "x.png",
            "caption": "b" * 1998 + FLAG})
        self.assertEqual(whole["caption"],
                         "b" * 1998 + FLAG)


if __name__ == "__main__":
    unittest.main()
