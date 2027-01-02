"""Devon web cap after ZWNJ / CR, before FF9E.

Before: caps dropped the trailing cluster before
a modifier, mark, VS, ZWJ or ZWNJ, after a
prepend or ZWJ, after an Indic linker and inside
a Hangul syllable, but a cap landing after a
ZWNJ kept the dangling non-joiner alone at the
end, a cap landing between CR and LF kept the
lone CR (the CRLF cluster split), and a cap
landing before a halfwidth voiced/semi-voiced
sound mark (U+FF9E/U+FF9F, grapheme Extend but
not category M) kept the unvoiced base alone --
in every capped copy, both UIs, and the server
caps. Read-aloud chunks split the same way at
a ZWNJ or a halfwidth sound mark.

After: a cap after a ZWNJ or between CR/LF drops
only the dangling ZWNJ/CR (the base stands); a
cap before U+FF9E/U+FF9F drops the trailing
cluster whole; read-aloud backs its cut off
both. A whole cluster inside the cap stands.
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
MEEM = "\u0645"
ZWNJ = "\u200c"
KANA = "\uff76"
VOICED = "\uff9e"
SEMI = "\uff9f"
# attachment_name cap is 200 UTF-16 units; all
# characters here are one unit each.
ZWNJ_SPLIT = "a" * 198 + MEEM + ZWNJ + "tail"
CR_SPLIT = "b" * 199 + "\r" + "\n" + "tail"
VOICED_SPLIT = "c" * 199 + KANA + VOICED + "tail"
SEMI_SPLIT = "d" * 199 + KANA + SEMI + "tail"
ZWNJ_WHOLE = "e" * 197 + MEEM + ZWNJ + "b"
VOICED_WHOLE = "f" * 198 + KANA + VOICED
CRLF_WHOLE = "g" * 198 + "\r\n"
# read-aloud maxLen 40 hard cut.
CHUNK_ZWNJ = "a" * 38 + MEEM + ZWNJ + "b" * 10
CHUNK_VOICED = "a" * 39 + KANA + VOICED + "b" * 10


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class CapZwnjTests(unittest.TestCase):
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
""" % json.dumps([ZWNJ_SPLIT, CR_SPLIT,
                  VOICED_SPLIT, SEMI_SPLIT,
                  ZWNJ_WHOLE, VOICED_WHOLE,
                  CRLF_WHOLE])
        for ui in self._run(script, blocks):
            self.assertEqual(ui[0], "a" * 198 + MEEM)
            self.assertEqual(ui[1], "b" * 199)
            self.assertEqual(ui[2], "c" * 199)
            self.assertEqual(ui[3], "d" * 199)
            self.assertEqual(
                ui[4], "e" * 197 + MEEM + ZWNJ + "b")
            self.assertEqual(
                ui[5], "f" * 198 + KANA + VOICED)
            self.assertEqual(
                ui[6], "g" * 198 + "\r\n")

    def test_server_cap(self):
        def cap(text):
            return web_mod._clean_media_descriptor({
                "id": "m1", "kind": "image",
                "name": "x.png",
                "caption": text})["caption"]
        # caption cap 2000 codepoints.
        self.assertEqual(
            cap("a" * 1998 + MEEM + ZWNJ + "tail"),
            "a" * 1998 + MEEM)
        self.assertEqual(
            cap("b" * 1999 + "\r\n" + "tail"),
            "b" * 1999)
        self.assertEqual(
            cap("c" * 1999 + KANA + VOICED + "tail"),
            "c" * 1999)
        self.assertEqual(
            cap("d" * 1999 + KANA + SEMI + "tail"),
            "d" * 1999)
        self.assertEqual(
            cap("e" * 1997 + MEEM + ZWNJ + "b"),
            "e" * 1997 + MEEM + ZWNJ + "b")
        self.assertEqual(
            cap("f" * 1998 + KANA + VOICED),
            "f" * 1998 + KANA + VOICED)
        self.assertEqual(
            cap("g" * 1998 + "\r\n"),
            "g" * 1998 + "\r\n")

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
""" % json.dumps([CHUNK_ZWNJ, CHUNK_VOICED])
        for ui in self._run(script, blocks):
            self.assertEqual(ui[0][0], "a" * 38)
            self.assertTrue(ui[0][1].startswith(
                MEEM + ZWNJ))
            self.assertEqual(ui[1][0], "a" * 39)
            self.assertTrue(ui[1][1].startswith(
                KANA + VOICED))


if __name__ == "__main__":
    unittest.main()
