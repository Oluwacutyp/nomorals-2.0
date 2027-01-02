"""Devon web print stylesheet (audit92).

Before: neither UI had any @media print rules.
Printing (or saving as PDF) in the default dark
theme put near-white text on paper-white because
printers drop backgrounds by default; the vercel
transcript was clipped to its 55vh scroll box so
only the visible slice printed; collapsed long
messages and captions stayed clipped at 16em
behind their fade mask; and the composer, search
bar, buttons, panels, toast and lightbox all
printed as junk around the words.

After: both UIs carry a print block that forces
black-on-white, unclips the transcript and every
collapsed message, hides interactive chrome, and
keeps each message row on one page where it fits.
Screen rendering is untouched.
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
CSS = (ROOT / "web/vercel/styles.css").read_text()
PY = (ROOT / "nomorals/social/chat/web.py").read_text()


def _print_block(source):
    i = source.index("@media print")
    depth = 0
    for j in range(source.index("{", i), len(source)):
        if source[j] == "{":
            depth += 1
        elif source[j] == "}":
            depth -= 1
            if depth == 0:
                return source[i:j + 1]
    raise AssertionError("unclosed @media print block")


class PrintTests(unittest.TestCase):
    def test_vercel_print(self):
        block = _print_block(CSS)
        flat = re.sub(r"\s+", " ", block)
        # black on white regardless of theme
        self.assertIn("background: #fff", flat)
        self.assertIn("color: #000", flat)
        self.assertIn("color-scheme: light", flat)
        # transcript unclipped from its scroll box
        self.assertIn(".chat-log", flat)
        self.assertIn("max-height: none", flat)
        self.assertIn("overflow: visible", flat)
        # collapsed long messages/captions print in full
        self.assertIn(".longmsg-collapsed", flat)
        self.assertIn("mask-image: none", flat)
        # interactive chrome does not print
        for sel in (".topbar", ".chat-form",
                    ".chat-search-bar", ".toast",
                    ".modal", ".chat-lightbox",
                    "button", "input", "textarea"):
            self.assertIn(sel, flat)
        self.assertIn("display: none", flat)
        self.assertIn('[id$="-bar"]', flat)
        # rows stay together; bubbles bordered, not filled
        self.assertIn("break-inside: avoid", flat)
        self.assertIn(".chat-bubble", flat)
        self.assertIn("border: 1px solid #999", flat)
        # audio players are dead weight on paper
        self.assertIn("audio", flat)

    def test_console_print(self):
        block = _print_block(PY)
        flat = re.sub(r"\s+", "", block)
        self.assertIn("background:#fff", flat)
        self.assertIn("color:#000", flat)
        self.assertIn("color-scheme:light", flat)
        self.assertIn("#log", flat)
        self.assertIn("min-height:0", flat)
        self.assertIn(".longmsg-collapsed", flat)
        self.assertIn("max-height:none", flat)
        self.assertIn("mask-image:none", flat)
        for sel in ("button", "input", "textarea",
                    "select", "#searchbar", "#lightbox",
                    "#shortcutsmodal", "audio"):
            self.assertIn(sel, flat)
        self.assertIn("display:none", flat)
        self.assertIn('[id$="bar"]', flat)
        self.assertIn("break-inside:avoid", flat)
        self.assertIn(".row", flat)
        self.assertIn("border:1pxsolid#999", flat)


if __name__ == "__main__":
    unittest.main()
