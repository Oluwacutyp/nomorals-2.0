"""Devon web input-zoom floor (audit89).

Before: text-entry controls sat below 16px, so iOS
Safari auto-zoomed the page on focus and left it
zoomed. Panel search/date/datetime inputs in both
UIs had no font rule at all (UA default ~13px),
vercel settings inputs were fixed at 15px, and the
composer/search/edit boxes inherit the body size,
which the small text-size setting scales to
14.4px. Tapping any of them on iPhone shifted the
whole layout.

After: both stylesheets floor every text-entry
control at max(16px, scaled size) -- never below
the 16px zoom threshold, still growing with the
large/xlarge text sizes. The viewport keeps user
zoom enabled (no maximum-scale / user-scalable
lock, which would trade the bug for an
accessibility failure).
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
CSS = (ROOT / "web/vercel/styles.css").read_text()
HTML = (ROOT / "web/vercel/index.html").read_text()
PY = (ROOT / "nomorals/social/chat/web.py").read_text()

FLOOR = re.compile(
    r"font-size:\s*max\(\s*16px\s*,\s*"
    r"calc\(\s*16px\s*\*\s*var\(--text-scale")


def _floor_rule(source):
    """The rule carrying the 16px floor, or None."""
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", source):
        if FLOOR.search(m.group(2)):
            return m
    return None


class InputZoomTests(unittest.TestCase):
    def test_vercel_floor(self):
        m = _floor_rule(CSS)
        self.assertIsNotNone(m, "no 16px floor rule")
        sel = m.group(1)
        # Every text-entry kind is covered, checkbox /
        # radio / file (no keyboard, no zoom) excluded.
        self.assertIn('input:not([type="checkbox"])', sel)
        self.assertIn(':not([type="radio"])', sel)
        self.assertIn(':not([type="file"])', sel)
        self.assertIn("select", sel)
        self.assertIn("textarea", sel)
        # Beats the equal-specificity inherit rules for
        # composer / search / edit box by coming later.
        self.assertGreater(m.start(),
                           CSS.index(".chat-form textarea"))
        self.assertGreater(m.start(),
                           CSS.index(".chat-edit-box"))
        # User zoom stays enabled.
        self.assertNotIn("maximum-scale", HTML)
        self.assertNotIn("user-scalable", HTML)

    def test_console_floor(self):
        m = _floor_rule(PY)
        self.assertIsNotNone(m, "no 16px floor rule")
        sel = m.group(1)
        self.assertIn("input:not([type=checkbox])", sel)
        self.assertIn(":not([type=radio])", sel)
        self.assertIn(":not([type=file])", sel)
        self.assertIn("select", sel)
        self.assertIn("textarea", sel)
        # Later than the #text/#search/editbox inherit.
        self.assertGreater(m.start(),
                           PY.index("#text,#search"))
        self.assertNotIn("maximum-scale", PY)
        self.assertNotIn("user-scalable", PY)


if __name__ == "__main__":
    unittest.main()
