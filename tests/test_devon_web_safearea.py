"""Devon web safe-area insets (audit91).

Before: neither UI declared viewport-fit=cover and
no env(safe-area-inset-*) appeared anywhere, so on a
notched phone the page was letterboxed away from the
screen edges (blank bars in landscape) and fixed /
sticky surfaces -- toast, lightbox, modal, topbar --
had no inset keeping their controls clear of the
notch, camera cutout and home indicator.

After: both viewports opt into viewport-fit=cover
(user zoom stays enabled) and every edge surface
pads by max(existing padding, env(safe-area-inset-*))
so non-notch rendering is byte-for-byte the same
layout while notch/cutout/home-indicator areas are
kept clear.
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
HTML = (ROOT / "web/vercel/index.html").read_text()
CSS = (ROOT / "web/vercel/styles.css").read_text()
PY = (ROOT / "nomorals/social/chat/web.py").read_text()

SIDES = ["top", "right", "bottom", "left"]


def _viewport(source):
    m = re.search(
        r'<meta name="viewport" content="([^"]+)">',
        source)
    assert m, "viewport meta missing"
    return m.group(1)


class SafeAreaTests(unittest.TestCase):
    def test_viewport_cover_both_uis(self):
        for source in (HTML, PY):
            content = _viewport(source)
            self.assertIn("viewport-fit=cover", content)
            self.assertIn("width=device-width", content)
            # User zoom must stay enabled (audit89).
            self.assertNotIn("maximum-scale", content)
            self.assertNotIn("user-scalable=no", content)

    def test_edge_surfaces_padded_both_uis(self):
        # Every inset side is honoured in both UIs.
        for side in SIDES:
            self.assertIn(
                "env(safe-area-inset-%s" % side, CSS)
            self.assertIn(
                "env(safe-area-inset-%s" % side, PY)
        # Vercel edge surfaces: sticky topbar, main,
        # fixed toast, modal, lightbox.
        for needle in (
                ".topbar {", "main {", ".toast {",
                ".modal {", ".chat-lightbox {"):
            i = CSS.index(needle)
            block = CSS[i:CSS.index("}", i)]
            self.assertIn("safe-area-inset", block,
                          needle)
        # Console edge surfaces: main, lightbox,
        # shortcuts modal, sticky jump-to-new.
        for needle in (
                "main{", "#lightbox{",
                "#shortcutsmodal{", "#jumpnew{"):
            i = PY.index(needle)
            block = PY[i:PY.index("}", i)]
            self.assertIn("safe-area-inset", block,
                          needle)
        # Existing padding is the floor, never shrunk:
        # max(<old>, env(...)) everywhere it is used.
        for source in (CSS, PY):
            for m in re.finditer(
                    r"env\(safe-area-inset-", source):
                before = source[max(0, m.start() - 40):
                                m.start()]
                self.assertIn("max(", before, before)


if __name__ == "__main__":
    unittest.main()
