"""Download stem cap never splits a grapheme cluster.

Before: the stem budget (200 units / 240 bytes UI,
120 graphemes then byte-trim server) cut inside a
cluster, so a long name saved with an altered last
character -- e for e-acute, a lone regional
indicator for a flag, a thumb without its skin
tone, half a ZWJ family, a dead Indic consonant.
After: a cluster the budget cannot hold whole
drops whole; a whole cluster inside stands.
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

# UI stem budget with .pdf: 196 units, 236 bytes.
CASES = [
    ("a" * 195 + "e\u0301" + "b" * 20 + ".pdf",
     "a" * 195 + ".pdf"),
    ("a" * 194 + "e\u0301" + "b" * 20 + ".pdf",
     "a" * 194 + "e\u0301.pdf"),
    ("a" * 194 + "\U0001f1ec\U0001f1e7" + "b" * 20
     + ".pdf", "a" * 194 + ".pdf"),
    ("a" * 192 + "\U0001f1ec\U0001f1e7" + "b" * 20
     + ".pdf",
     "a" * 192 + "\U0001f1ec\U0001f1e7.pdf"),
    ("a" * 194 + "\U0001f44d\U0001f3fd" + "b" * 20
     + ".pdf", "a" * 194 + ".pdf"),
    ("a" * 194 + "\U0001f468\u200d\U0001f469"
     + "b" * 20 + ".pdf", "a" * 194 + ".pdf"),
    ("a" * 193 + "\U0001f468\u200d\U0001f469"
     + "b" * 20 + ".pdf", "a" * 193 + ".pdf"),
    ("a" * 195 + "1\ufe0f\u20e3" + "b" * 20
     + ".pdf", "a" * 195 + ".pdf"),
    ("a" * 194 + "\u0915\u094d\u0937" + "b" * 20
     + ".pdf", "a" * 194 + ".pdf"),
    ("a" * 195 + "\u1100\u1161" + "b" * 20
     + ".pdf", "a" * 195 + ".pdf"),
    ("a" * 195 + "\u0600x" + "b" * 20 + ".pdf",
     "a" * 195 + ".pdf"),
    # Byte budget: 78 CJK = 234 bytes, e fits (235),
    # its combining mark (2 bytes) does not.
    ("\u6f22" * 78 + "e\u0301" + "b" * 20 + ".pdf",
     "\u6f22" * 78 + ".pdf"),
    ("\u6f22" * 77 + "\U0001f1ec\U0001f1e7"
     + "b" * 20 + ".pdf", "\u6f22" * 77 + ".pdf"),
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
class DownloadClusterTests(unittest.TestCase):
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
        # Server byte trim after the grapheme cap
        # must drop clusters whole, not code points.
        cases = [
            ("\u6f22" * 78 + "e\u0301" + "b" * 20
             + ".pdf", "\u6f22" * 78 + ".pdf"),
            ("\u6f22" * 77
             + "\U0001f1ec\U0001f1e7" + "b" * 20
             + ".pdf", "\u6f22" * 77 + ".pdf"),
            ("\u6f22" * 77
             + "\U0001f44d\U0001f3fd" + "b" * 20
             + ".pdf", "\u6f22" * 77 + ".pdf"),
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
