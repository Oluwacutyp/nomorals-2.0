"""Devon web increased-contrast support.

Before: neither UI answered prefers-contrast. A user who
turned on Increased Contrast (macOS/iOS) or More Contrast
(Android) got the same palette: faint small text at
3.4-4.4:1 and hairline borders at 1.3-1.8:1, exactly the
elements that setting exists to strengthen. Reduced
motion and forced colors were honoured; contrast was not.

After: both UIs carry a prefers-contrast: more block that
raises muted/faint text to at least 7:1 and borders to at
least 3:1 in both themes, un-dims opacity-faded text, and
thickens the focus outline. Normal rendering untouched.
"""
import pathlib
import re
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
CSS = (ROOT / "web/vercel/styles.css").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


def _media_block(source):
    match = re.search(r"@media \(prefers-contrast: more\)\s*\{",
                      source)
    if not match:
        return None
    depth = 1
    i = match.end()
    while i < len(source) and depth:
        if source[i] == "{":
            depth += 1
        elif source[i] == "}":
            depth -= 1
        i += 1
    return source[match.end():i - 1]


def _vars(block, selector):
    match = re.search(re.escape(selector) + r"\s*\{([^}]*)\}",
                      block)
    if not match:
        return {}
    return dict(re.findall(r"(--[\w-]+)\s*:\s*(#[0-9a-fA-F]{6})",
                           match.group(1)))


def _lum(hexcolor):
    parts = [int(hexcolor[i:i + 2], 16) / 255
             for i in (1, 3, 5)]
    parts = [c / 12.92 if c <= 0.03928
             else ((c + 0.055) / 1.055) ** 2.4
             for c in parts]
    return (0.2126 * parts[0] + 0.7152 * parts[1]
            + 0.0722 * parts[2])


def _ratio(a, b):
    la, lb = _lum(a), _lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


# Surfaces each UI's secondary text and borders sit on.
SURFACES = {
    "vercel": {"dark": ["#0f1115", "#171a21", "#1c2029"],
               "light": ["#f4f5f8", "#eceef3", "#ffffff"]},
    "console": {"dark": ["#101418", "#1d2630", "#161e27"],
                "light": ["#f4f5f8", "#ffffff", "#eceef3"]},
}
TEXT_VARS = {"vercel": ["--muted", "--faint"],
             "console": ["--muted"]}


class ContrastTests(unittest.TestCase):
    def _check(self, name, source):
        block = _media_block(source)
        self.assertIsNotNone(
            block, name + " ignores prefers-contrast")
        for theme, selector in (
                ("dark", ":root"),
                ("light", ':root[data-theme="light"]')):
            values = _vars(block, selector)
            for var in TEXT_VARS[name]:
                self.assertIn(var, values,
                              name + " " + theme + " " + var)
                for surface in SURFACES[name][theme]:
                    self.assertGreaterEqual(
                        _ratio(values[var], surface), 7.0,
                        "%s %s %s on %s" % (name, theme, var,
                                             surface))
            self.assertIn("--line", values)
            for surface in SURFACES[name][theme]:
                self.assertGreaterEqual(
                    _ratio(values["--line"], surface), 3.0,
                    "%s %s --line on %s" % (name, theme,
                                             surface))
        self.assertRegex(block, r"opacity\s*:\s*1\b",
                         name + " keeps faded text faded")
        self.assertRegex(
            block, r":focus-visible[^{]*\{[^}]*"
                   r"outline\s*:\s*3px",
            name + " focus outline not thickened")

    def test_vercel_ui_answers_increased_contrast(self):
        self._check("vercel", CSS)

    def test_console_ui_answers_increased_contrast(self):
        self._check("console", CONSOLE)


if __name__ == "__main__":
    unittest.main()
