"""Download names keep their extension under the cap.

Before: the 200-unit UI cap (120 graphemes server)
cut the tail, so a long report.pdf saved with no
extension at all; 200 CJK/emoji units also exceed
the 255-byte filesystem name limit, superscript
device names (COM¹) slipped the reserved check,
and deprecated/interlinear format controls rode
along invisible. After: the stem is capped so the
extension (incl. .tar.gz) survives within both the
unit and a 240-byte budget, superscript device
stems are suffixed, and the remaining format
controls drop. Ordinary names unchanged.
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
    ("a" * 250 + ".pdf", "a" * 196 + ".pdf"),
    ("a" * 250 + ".tar.gz", "a" * 193 + ".tar.gz"),
    ("report." + "x" * 250, "report." + "x" * 193),
    ("漢" * 150 + ".png", "漢" * 78 + ".png"),
    ("\U0001f600" * 120 + ".png",
     "\U0001f600" * 59 + ".png"),
    ("COM¹.txt", "COM¹_.txt"),
    ("lpt²", "lpt²_"),
    ("in\u206avoice\ufff9.pdf", "invoice.pdf"),
    ("a\u034fb\u17b4c.pdf", "abc.pdf"),
    ("normal name (1).pdf", "normal name (1).pdf"),
    (".hidden", ".hidden"),
]


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class DownloadExtTests(unittest.TestCase):
    def test_ui_names(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join(
                _extract(source, marker) for marker in
                ("documents-panel", "images-panel",
                 "video-panel", "lightbox")))
        vals = [c[0] for c in CASES]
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
        for ui in json.loads(result.stdout):
            for (raw, want), got in zip(CASES, ui):
                self.assertEqual(
                    got, [want] * 4, raw[:40])
                self.assertLessEqual(
                    len(want.encode()), 240)

    def test_server_names(self):
        cases = [
            ("a" * 250 + ".pdf", "a" * 116 + ".pdf"),
            ("a" * 250 + ".tar.gz",
             "a" * 113 + ".tar.gz"),
            ("漢" * 150 + ".png", "漢" * 78 + ".png"),
            ("COM¹.txt", "COM¹_.txt"),
            ("in\u206avoice\ufff9.pdf",
             "invoice.pdf"),
            ("normal name (1).pdf",
             "normal name (1).pdf"),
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
