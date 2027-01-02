"""Devon web download-name sanitization.

Before: the panel/lightbox download-name helpers
only replaced path separators and C0 controls, so
a saved name could be a Windows device name
(CON, con.txt, aux.tar.gz), carry Windows-illegal
characters (<>:"|?*), hide its real extension
behind bidi/format controls (invoice<RLO>fdp.exe
reads as a PDF), end in dots/spaces Windows
silently strips, be spaces only, or end in a lone
surrogate when the 200-unit cap split an astral
character. The inline chat download used the raw
media name unsanitized, and the server media name
kept device names and illegal characters too.

After: every download surface (documents/images/
video panels, lightbox, inline chat, server media
name and descriptor) yields a name that saves as
shown: illegal and format characters neutralized,
trailing dots/spaces trimmed, device stems
suffixed, empty names fall back, and the cap
never leaves a lone surrogate. Ordinary names,
leading dots and ZWJ/ZWNJ survive. Landed not
live.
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
    ("CON", "CON_"),
    ("con.txt", "con_.txt"),
    ("aux.tar.gz", "aux_.tar.gz"),
    ("COM1", "COM1_"),
    ("lpt9.png", "lpt9_.png"),
    ("PrN.pdf", "PrN_.pdf"),
    ("con .txt", "con_.txt"),
    ("file.txt ", "file.txt"),
    ("file.txt.", "file.txt"),
    ("file...   ", "file"),
    ('a:b?c*d"e<f>g|h.txt', "a-b-c-d-e-f-g-h.txt"),
    ("invoice\u202efdp.exe", "invoicefdp.exe"),
    ("report\u2066final\u2069.pdf",
     "reportfinal.pdf"),
    ("\u200b\ufeff.txt", ".txt"),
    ("normal name (1).pdf", "normal name (1).pdf"),
    ("caf\u00e9 \U0001f600.png",
     "caf\u00e9 \U0001f600.png"),
    ("../evil\\path.pdf", "..-evil-path.pdf"),
    (".hidden", ".hidden"),
    # Consol105: the stem caps, the extension
    # survives (was "a" * 199, extension amputated).
    ("a" * 199 + "\U0001f600.png",
     "a" * 196 + ".png"),
]


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class DownloadNameTests(unittest.TestCase):
    def _ui_names(self, vals):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join(
                _extract(source, marker) for marker in
                ("documents-panel", "images-panel",
                 "video-panel", "lightbox")))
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
        return json.loads(result.stdout)

    def test_ui_download_names(self):
        vals = [c[0] for c in CASES] + ["   ", "..."]
        for ui in self._ui_names(vals):
            for (raw, want), got in zip(CASES, ui):
                self.assertEqual(
                    got, [want, want, want, want],
                    raw)
            self.assertEqual(
                ui[-2], ["file", "file", "file",
                         "image"])
            self.assertEqual(
                ui[-1], ["file", "file", "file",
                         "image"])

    def test_server_media_names(self):
        for raw, want in CASES:
            if raw.startswith("../"):
                # Server basename + backslash strip.
                want = "evilpath.pdf"
            if raw == ".hidden":
                # Server strips leading dots.
                want = "hidden"
            if raw == "\u200b\ufeff.txt":
                want = "txt"
            if raw.startswith("a" * 199):
                # Server cap 120 graphemes incl. ext.
                want = "a" * 116 + ".png"
            ref = MediaRef(path="/tmp/x", name=raw)
            self.assertEqual(
                web_mod._media_name(
                    ref, "application/pdf"),
                want, raw)
            desc = web_mod._clean_media_descriptor(
                {"id": "abc123", "kind": "document",
                 "name": raw})
            self.assertEqual(desc["name"], want, raw)

    def test_inline_download_sanitized(self):
        self.assertIn(
            "node.download = documentDownloadName("
            "{name: name})", JS)
        self.assertNotIn("node.download = name", JS)
        self.assertIn(
            "node.download=documentDownloadName("
            "{name:m.name})", CONSOLE)
        self.assertNotIn(
            "node.download=m.name", CONSOLE)


if __name__ == "__main__":
    unittest.main()
