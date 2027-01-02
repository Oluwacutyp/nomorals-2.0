"""Padded / lookalike Windows device download names.

Before: the device-name check compared the raw stem
segment exactly, so padding a device name with a
leading space or dot (both trimmed by browsers and
save dialogs), a no-break space, a joiner, a
variation selector or a Hangul filler, or spelling
it in fullwidth / mathematical / circled letters,
saved a name that reads as -- and after the trim
becomes -- the reserved device name. COM0/LPT0 and
superscript zero slipped too. After: the check keys
on the stem with edge padding stripped and
compatibility forms folded, and suffixes the stem;
ordinary names (conan, com10, leading-dot hidden
files, accented con) survive untouched.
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

# (raw, UI want, server want). The server strips
# leading dots/spaces and non-printables first, so
# its want drops that padding; the suffix is the
# point on every surface.
CASES = [
    (" con.txt", " con_.txt", "con_.txt"),
    (".con.txt", ".con_.txt", "con_.txt"),
    ("..aux.tar.gz", "..aux_.tar.gz", "aux_.tar.gz"),
    (" . con.txt", " . con_.txt", "con_.txt"),
    ("\u00a0con.txt", "\u00a0con_.txt", "con_.txt"),
    ("\u200dcon.txt", "\u200dcon_.txt", "con_.txt"),
    ("con\u200d.txt", "con\u200d_.txt", "con_.txt"),
    ("con\u200c.txt", "con\u200c_.txt", "con_.txt"),
    ("con\ufe0f.txt", "con\ufe0f_.txt",
     "con\ufe0f_.txt"),
    ("con\u3164.txt", "con\u3164_.txt",
     "con\u3164_.txt"),
    ("con\u00a0.txt", "con\u00a0_.txt", "con_.txt"),
    ("\uff23\uff2f\uff2e.txt",
     "\uff23\uff2f\uff2e_.txt",
     "\uff23\uff2f\uff2e_.txt"),
    ("\U0001d402\U0001d40e\U0001d40d.txt",
     "\U0001d402\U0001d40e\U0001d40d_.txt",
     "\U0001d402\U0001d40e\U0001d40d_.txt"),
    ("\u24b8\u24c4\u24c3.txt",
     "\u24b8\u24c4\u24c3_.txt",
     "\u24b8\u24c4\u24c3_.txt"),
    ("COM0.txt", "COM0_.txt", "COM0_.txt"),
    ("lpt0", "lpt0_", "lpt0_"),
    ("COM\u2070.txt", "COM\u2070_.txt",
     "COM\u2070_.txt"),
    ("c\u200don.txt", "c\u200don_.txt", "con_.txt"),
    ("co\ufe0fn.txt", "co\ufe0fn_.txt",
     "co\ufe0fn_.txt"),
    ("\u3164con.txt", "\u3164con_.txt",
     "\u3164con_.txt"),
    ("conan.txt", "conan.txt", "conan.txt"),
    ("com10.txt", "com10.txt", "com10.txt"),
    (".hidden", ".hidden", "hidden"),
    ("c\u00f3n.txt", "c\u00f3n.txt", "c\u00f3n.txt"),
    ("normal name (1).pdf",
     "normal name (1).pdf", "normal name (1).pdf"),
]


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class DownloadDeviceTests(unittest.TestCase):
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
            for (raw, want, _srv), got in zip(
                    CASES, ui):
                self.assertEqual(
                    got, [want] * 4, repr(raw))

    def test_server_names(self):
        for raw, _ui, want in CASES:
            ref = MediaRef(path="/tmp/x", name=raw)
            self.assertEqual(
                web_mod._media_name(
                    ref, "application/pdf"),
                want, repr(raw))
            desc = web_mod._clean_media_descriptor(
                {"id": "abc123", "kind": "document",
                 "name": raw})
            self.assertEqual(desc["name"], want,
                             repr(raw))


if __name__ == "__main__":
    unittest.main()
