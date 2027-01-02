"""Devon web cap newer prepend/linker classes.

Before: systematic Intl.Segmenter scans
(prepend + letter one cluster; consonant +
linker + consonant one cluster) found
prepend and Indic linker codepoints the
cap sets never named: prepends U+113D1,
U+1193F, U+11941, U+11A84-U+11A89,
U+11D46, U+11F02 and linkers U+1A60,
U+1B44, U+1BAB, U+A9C0, U+AAF6, U+10A3F,
U+113D0, U+1193E, U+11A99, U+11F42. A cap
after such a prepend kept the dangling
prepend, a cap before a mark on its base
left the prepend behind, a cap after such
a linker kept the dead consonant, and a
cap before a mark after its conjunct kept
the first consonant plus linker -- in all
127 capped copies per UI and the server
caps. The UI linker-end trigger also
lacked the regex u flag, so no astral
linker (old or new) ever fired it.
Read-aloud split the same way.

After: every cap copy, the server caps
and read-aloud name the full sets; the
dangling prepend drops alone, a dropped
cluster takes its prepend prefix, a
conjunct drops whole; a whole cluster
inside the cap stands. Landed not live.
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
PREP = "\U00011941"      # Dives Akuru initial ra
DCONS = "\U0001190c"
BCONS = "\u1b13"         # Balinese ka
BLINK = "\u1b44"         # Balinese adeg adeg
KCONS = "\U00011f12"     # Kawi ka
KLINK = "\U00011f42"     # Kawi conjoinder
MARK = "\u0301"
# attachment_name cap 200 UTF-16 units:
# astral chars two units, BMP one each.
PREP_SPLIT = "a" * 198 + PREP + DCONS + "t"
PREP_WHOLE = "b" * 196 + PREP + DCONS
PREP_MARK = "c" * 197 + PREP + "a" + MARK + "t"
LINK_SPLIT = "d" * 198 + BCONS + BLINK + BCONS
LINK_WHOLE = "e" * 197 + BCONS + BLINK + BCONS
LINK_MARK = "f" * 197 + BCONS + BLINK + BCONS \
    + MARK + "t"
KLINK_SPLIT = "g" * 196 + KCONS + KLINK + KCONS
CHUNK_PREP = "a" * 38 + PREP + DCONS + "b" * 10
CHUNK_LINK = "c" * 38 + BCONS + BLINK + BCONS \
    + "d" * 10


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class CapPrepLinkTests(unittest.TestCase):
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
""" % json.dumps([PREP_SPLIT, PREP_WHOLE,
                  PREP_MARK, LINK_SPLIT,
                  LINK_WHOLE, LINK_MARK,
                  KLINK_SPLIT])
        for ui in self._run(script, blocks):
            self.assertEqual(ui[0], "a" * 198)
            self.assertEqual(ui[1], PREP_WHOLE)
            self.assertEqual(ui[2], "c" * 197)
            self.assertEqual(ui[3], "d" * 198)
            self.assertEqual(ui[4], LINK_WHOLE)
            self.assertEqual(ui[5], "f" * 197)
            self.assertEqual(ui[6], "g" * 196)

    def test_server_cap(self):
        def cap(text):
            return web_mod._clean_media_descriptor({
                "id": "m1", "kind": "image",
                "name": "x.png",
                "caption": text})["caption"]
        # caption cap 2000 codepoints.
        self.assertEqual(
            cap("a" * 1999 + PREP + DCONS),
            "a" * 1999)
        self.assertEqual(
            cap("b" * 1998 + PREP + DCONS),
            "b" * 1998 + PREP + DCONS)
        self.assertEqual(
            cap("c" * 1998 + PREP + "a" + MARK),
            "c" * 1998)
        self.assertEqual(
            cap("d" * 1998 + BCONS + BLINK
                + BCONS), "d" * 1998)
        self.assertEqual(
            cap("e" * 1997 + BCONS + BLINK
                + BCONS + MARK), "e" * 1997)
        self.assertEqual(
            cap("g" * 1998 + KCONS + KLINK
                + KCONS), "g" * 1998)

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
""" % json.dumps([CHUNK_PREP, CHUNK_LINK])
        for ui in self._run(script, blocks):
            self.assertEqual(ui[0][0], "a" * 38)
            self.assertTrue(ui[0][1].startswith(
                PREP + DCONS))
            self.assertEqual(ui[1][0], "c" * 38)
            self.assertTrue(ui[1][1].startswith(
                BCONS + BLINK + BCONS))


if __name__ == "__main__":
    unittest.main()
