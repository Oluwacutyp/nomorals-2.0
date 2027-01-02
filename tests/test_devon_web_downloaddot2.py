"""Remaining dot-lookalike download names.

Before: consol109 keyed five dot lookalikes
(fullwidth/ideographic/halfwidth/one-dot-leader/
small full stop), but a name spelled with a
middle dot, Greek ano teleia, Armenian/Syriac/
Ethiopic/Mongolian full stop, runic/Philippine
single punctuation, hyphenation point, dot
operator, raised dot or katakana middle dot
(con·txt, con։txt, con・txt) still read as a
reserved device name yet saved unsuffixed, a
long report·pdf lost its extension to the stem
cap, a trailing middle dot survived the trim,
and an extension longer than 64 chars was
amputated by the cap instead of preserved.
After: every dot lookalike separates stem and
extension (the original character is kept),
trailing lookalike dots trim, and extensions
up to 100 chars survive the cap. Ordinary names
(conan·txt, com10·txt, a Japanese title with
・ inside) survive untouched.
"""
import json
import pathlib
import re
import shutil
import subprocess
import unittest

from nomorals.social.chat import web as web_mod
from nomorals.social.chat.base import MediaRef

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE

DOTS = ["\u00b7", "\u0387", "\u0589", "\u0701",
        "\u0702", "\u1362", "\u16eb", "\u1735",
        "\u1803", "\u2027", "\u22c5", "\u2e33",
        "\u30fb", "\uff65"]
CASES = [("con" + d + "txt", "con_" + d + "txt")
         for d in DOTS] + [
    ("aux\u00b7tar\u00b7gz", "aux_\u00b7tar\u00b7gz"),
    ("\u00b7con.txt", "\u00b7con_.txt"),
    ("COM1\u30fbtxt", "COM1_\u30fbtxt"),
    ("name\u00b7", "name"),
    ("name\u0589 ", "name"),
    ("conan\u00b7txt", "conan\u00b7txt"),
    ("com10\u30fbtxt", "com10\u30fbtxt"),
    ("c\u00f3n\u00b7txt", "c\u00f3n\u00b7txt"),
    ("\u30ec\u30dd\u30fc\u30c8\u30fbpdf",
     "\u30ec\u30dd\u30fc\u30c8\u30fbpdf"),
    ("normal name (1).pdf",
     "normal name (1).pdf"),
]


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class DownloadDot2Tests(unittest.TestCase):
    def test_ui_names(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join(
                _extract(source, marker) for marker in
                ("documents-panel", "images-panel",
                 "video-panel", "lightbox")))
        vals = [c[0] for c in CASES] + [
            "a" * 250 + "\u00b7pdf",
            "a" * 250 + "." + "x" * 80,
            "a" * 250 + ".tar\u00b7gz",
            "a" * 250 + "." + "\u00e9" * 80,
        ]
        script = """
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const vals = %s;
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {d: documentDownloadName," +
    " i: imageDownloadName," +
    " v: videoDownloadName," +
    " l: lightboxDownloadName};")();
  return vals.map(function (v) {
    return [f.d({name: v}), f.i({name: v}),
            f.v({name: v}), f.l({name: v})];
  });
});
console.log(JSON.stringify(out));
""" % json.dumps(vals)
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        wants = [c[1] for c in CASES] + [
            "a" * 196 + "\u00b7pdf",
            "a" * 119 + "." + "x" * 80,
            "a" * 193 + ".tar\u00b7gz",
            "a" * 79 + "." + "\u00e9" * 80,
        ]
        for ui in json.loads(result.stdout):
            for want, got in zip(wants, ui):
                self.assertEqual(got, [want] * 4,
                                 want[:40])
                self.assertLessEqual(
                    len(want.encode()), 240)

    def test_server_names(self):
        cases = CASES + [
            ("a" * 250 + "\u00b7pdf",
             "a" * 116 + "\u00b7pdf"),
            ("a" * 250 + "." + "x" * 80,
             "a" * 39 + "." + "x" * 80),
            ("a" * 250 + ".tar\u00b7gz",
             "a" * 113 + ".tar\u00b7gz"),
            ("a" * 250 + "." + "\u00e9" * 80,
             "a" * 39 + "." + "\u00e9" * 80),
        ]
        for raw, want in cases:
            ref = MediaRef(path="/tmp/x", name=raw)
            self.assertEqual(
                web_mod._media_name(
                    ref, "application/pdf"),
                want, raw[:40])
            desc = web_mod._clean_media_descriptor(
                {"id": "abc123", "kind": "document",
                 "name": raw})
            self.assertEqual(desc["name"], want,
                             raw[:40])


if __name__ == "__main__":
    unittest.main()
