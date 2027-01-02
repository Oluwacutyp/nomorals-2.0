"""Dot-lookalike / fullwidth download names.

Before: the download helpers keyed the extension
split, the device-name stem and the illegal-char
dash on ASCII only, so a name spelled with a
fullwidth or ideographic dot (con．txt, con。txt)
read as a reserved device name yet saved
unsuffixed, a long report．pdf lost its extension
to the stem cap, fullwidth path/illegal characters
(a／b, a＜b＞：c) rode through reading as the
characters they imitate, a trailing fullwidth dot
survived the trim, and an extension longer than
32 chars was amputated by the cap instead of
preserved. After: dot lookalikes separate stem
and extension (the original character is kept),
fullwidth illegal/path characters dash like their
ASCII forms, trailing lookalike dots trim, and
extensions up to 64 chars survive the cap.
Ordinary names (conan．txt, com10．txt, a Japanese
name with 。 inside) survive untouched.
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

CASES = [
    ("con\uff0etxt", "con_\uff0etxt"),
    ("con\u3002txt", "con_\u3002txt"),
    ("con\uff61txt", "con_\uff61txt"),
    ("con\u2024txt", "con_\u2024txt"),
    ("con\ufe52txt", "con_\ufe52txt"),
    ("aux\uff0etar\uff0egz", "aux_\uff0etar\uff0egz"),
    ("\uff0econ.txt", "\uff0econ_.txt"),
    ("COM1\uff0etxt", "COM1_\uff0etxt"),
    ("a\uff0fb.txt", "a-b.txt"),
    ("a\uff3cb.txt", "a-b.txt"),
    ("a\uff1cb\uff1e\uff1ac\uff02d\uff5ce"
     "\uff1ff\uff0ag.txt", "a-b--c-d-e-f-g.txt"),
    ("name\uff0e", "name"),
    ("name\u3002 ", "name"),
    ("conan\uff0etxt", "conan\uff0etxt"),
    ("com10\uff0etxt", "com10\uff0etxt"),
    ("c\u00f3n\uff0etxt", "c\u00f3n\uff0etxt"),
    ("\u30ec\u30dd\u30fc\u30c8\u3002pdf",
     "\u30ec\u30dd\u30fc\u30c8\u3002pdf"),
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
class DownloadDotTests(unittest.TestCase):
    def test_ui_names(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join(
                _extract(source, marker) for marker in
                ("documents-panel", "images-panel",
                 "video-panel", "lightbox")))
        vals = [c[0] for c in CASES] + [
            "a" * 250 + "\uff0epdf",
            "a" * 250 + "." + "x" * 40,
            "a" * 250 + ".tar\uff0egz",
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
            "a" * 196 + "\uff0epdf",
            "a" * 159 + "." + "x" * 40,
            "a" * 193 + ".tar\uff0egz",
        ]
        for ui in json.loads(result.stdout):
            for want, got in zip(wants, ui):
                self.assertEqual(got, [want] * 4,
                                 want[:40])
                self.assertLessEqual(
                    len(want.encode()), 240)

    def test_server_names(self):
        cases = CASES + [
            ("a" * 250 + "\uff0epdf",
             "a" * 116 + "\uff0epdf"),
            ("a" * 250 + "." + "x" * 40,
             "a" * 79 + "." + "x" * 40),
            ("a" * 250 + ".tar\uff0egz",
             "a" * 113 + ".tar\uff0egz"),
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
