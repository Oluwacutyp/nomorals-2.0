"""Devon web browser-chrome colour + favicon (audit97).

Before: neither UI declared a theme-color meta or a
favicon, and applyTheme never touched browser chrome,
so on a phone a dark Devon sat under a white address
bar (and a light Devon under a black one) and every
tab/history entry showed the browser's blank-page
icon, indistinguishable from any other page.

After: both heads carry a theme-color meta and an
inline SVG favicon (no extra request, identical in
both UIs). The boot script paints the chrome colour
from the resolved theme before first paint, and
applyTheme repaints it on every theme change --
toggle, OS flip on Auto, cross-tab storage, synced
preferences -- always the UI's own --bg for the
resolved theme, junk never reaching the meta tag.
"""
import json
import pathlib
import re
import shutil
import subprocess
import unittest
import urllib.parse

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CSS = (ROOT / "web/vercel/styles.css").read_text()
INDEX = (ROOT / "web/vercel/index.html").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


def _bg(source, light=False):
    if light:
        source = source.split(
            ':root[data-theme="light"]', 1)[1]
    m = re.search(r"--bg:\s*(#[0-9a-fA-F]{6})", source)
    assert m, "--bg missing"
    return m.group(1)


@unittest.skipUnless(shutil.which("node"), "node required")
class ChromeColorTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* theme:start.*?/\* theme:end \*/",
            source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        self.assertEqual(self._extract(JS),
                         self._extract(CONSOLE),
                         "pure theme block identical")
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {themeChromeColor};")();
  const c = f.themeChromeColor;
  return [
    c("dark", "#0f1115", "#f4f5f8"),
    c("light", "#0f1115", "#f4f5f8"),
    c("dark", "#101418", "#f4f5f8"),
    c("junk", "#101418", "#f4f5f8"),
    c(null, "#101418", "#f4f5f8"),
    c("light", "red", "#f4f5f8"),
    c("dark", "red", "#f4f5f8"),
    c("light", "#101418", "url(x)"),
    c("dark", null, null),
    c("light", null, null),
    c("dark", "#ABCDEF", "#f4f5f8"),
    c("dark", "#12345", "#f4f5f8"),
    c("dark", "#1234567", "#f4f5f8"),
  ];
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        first, second = json.loads(proc.stdout)
        self.assertEqual(first, second)
        self.assertEqual(first, [
            "#0f1115", "#f4f5f8", "#101418", "#101418",
            "#101418", "#f4f5f8", "#f4f5f8", "#101418",
            "#101418", "#f4f5f8", "#ABCDEF", "#f4f5f8",
            "#f4f5f8",
        ])

    def test_wiring_both_uis(self):
        vercel_dark, vercel_light = _bg(CSS), _bg(CSS, True)
        console_dark = _bg(CONSOLE)
        console_light = _bg(CONSOLE, True)
        for head, dark, light in (
                (INDEX, vercel_dark, vercel_light),
                (CONSOLE, console_dark, console_light)):
            # Meta starts at the dark background; the boot
            # script repaints it from the resolved theme
            # before the stylesheet / style block.
            self.assertIn(
                '<meta name="theme-color" content="%s">'
                % dark, head)
            boot = head.index("data-theme-boot")
            paint = head.index('meta[name="theme-color"]')
            self.assertGreater(paint, boot)
            self.assertIn('tc.content=d?"%s":"%s"'
                          % (dark, light), head)
        self.assertLess(INDEX.index('tc.content='),
                        INDEX.index("styles.css"))
        self.assertLess(CONSOLE.index('tc.content='),
                        CONSOLE.index("<style>"))
        # applyTheme repaints on every theme change.
        self.assertIn(
            'themeChromeColor(\n        resolved, "%s", "%s")'
            % (vercel_dark, vercel_light), JS)
        self.assertIn(
            'themeChromeColor(\nresolved,"%s","%s")'
            % (console_dark, console_light), CONSOLE)
        for source in (JS, CONSOLE):
            self.assertIn(
                "document.querySelector(\n"
                "      'meta[name=\"theme-color\"]')"
                if source is JS else
                "document.querySelector(\n"
                "'meta[name=\"theme-color\"]')", source)
        # Identical inline favicon in both heads, no
        # extra request, decodes to a real SVG.
        icons = []
        for head in (INDEX, CONSOLE):
            m = re.search(
                r'<link rel="icon" href="([^"]+)">', head)
            self.assertIsNotNone(m, "favicon missing")
            icons.append(m.group(1))
        self.assertEqual(icons[0], icons[1])
        self.assertTrue(
            icons[0].startswith("data:image/svg+xml,"))
        svg = urllib.parse.unquote(
            icons[0].split(",", 1)[1])
        self.assertIn("<svg", svg)
        self.assertIn(">D</text>", svg)


if __name__ == "__main__":
    unittest.main()
