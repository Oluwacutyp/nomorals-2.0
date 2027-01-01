"""Devon web theme toggle.

Before: both UIs were hardcoded dark — no light theme, no
respect for the OS preference, no choice at all.

After: a Theme button in both UIs cycles Auto -> Light ->
Dark, persisted per browser under one shared key. Auto
follows prefers-color-scheme live; a boot script in the page
head applies the stored choice before first paint, so there
is no flash of the wrong theme. Both palettes are CSS
variables; text/background pairs meet WCAG AA contrast in
both themes (computed, not eyeballed).
"""
import json
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CSS = (ROOT / "web/vercel/styles.css").read_text()
INDEX = (ROOT / "web/vercel/index.html").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


def _vars(block):
    return dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})\s*;",
                           block))


def _lum(hexcolor):
    rgb = [int(hexcolor[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    rgb = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
           for c in rgb]
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]


def _contrast(a, b):
    la, lb = _lum(a), _lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


@unittest.skipUnless(shutil.which("node"), "node required")
class ThemeLogicTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(r"/\* theme:start.*?/\* theme:end \*/",
                          source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        self.assertEqual(self._extract(JS), self._extract(CONSOLE),
                         "pure theme block must be identical")
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {themeChoice, themeResolve, themeNext, themeLabel};")();
  return {
    choices: [f.themeChoice("light"), f.themeChoice("dark"),
      f.themeChoice("auto"), f.themeChoice("sepia"),
      f.themeChoice(""), f.themeChoice(null), f.themeChoice(42),
      f.themeChoice("LIGHT")],
    resolve: [f.themeResolve("auto", true),
      f.themeResolve("auto", false), f.themeResolve("light", true),
      f.themeResolve("dark", false), f.themeResolve("junk", true),
      f.themeResolve("junk", false)],
    next: [f.themeNext("auto"), f.themeNext("light"),
      f.themeNext("dark"), f.themeNext("junk")],
    labels: [f.themeLabel("auto", true), f.themeLabel("auto", false),
      f.themeLabel("light", true), f.themeLabel("dark", false),
      f.themeLabel("junk", true)],
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(["node", "-e", script,
                               json.dumps(blocks)],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        first, second = json.loads(proc.stdout)
        self.assertEqual(first, second)
        self.assertEqual(first["choices"],
                         ["light", "dark", "auto", "auto", "auto",
                          "auto", "auto", "auto"])
        self.assertEqual(first["resolve"],
                         ["dark", "light", "light", "dark",
                          "dark", "light"])
        self.assertEqual(first["next"],
                         ["light", "dark", "auto", "light"])
        self.assertEqual(first["labels"],
                         ["Theme: Auto (dark)", "Theme: Auto (light)",
                          "Theme: Light", "Theme: Dark",
                          "Theme: Auto (dark)"])

    def test_wiring_and_no_flash(self):
        # Boot script applies stored choice before CSS in both UIs.
        self.assertLess(INDEX.index("devon.theme.v1"),
                        INDEX.index("styles.css"))
        self.assertLess(CONSOLE.index("devon.theme.v1"),
                        CONSOLE.index("<style>"))
        for source in (INDEX, CONSOLE):
            self.assertIn("prefers-color-scheme: dark", source)
            self.assertIn("dataset.theme", source)
        # Buttons + wiring both UIs.
        self.assertIn('id="theme-btn"', INDEX)
        self.assertIn('id="themebtn"', CONSOLE)
        for source in (JS, CONSOLE):
            self.assertIn("devon.theme.v1", source)
            self.assertIn("themeNext(choice)", source)
            self.assertIn("prefers-color-scheme: dark", source)
            self.assertIn('"storage"', source)
            self.assertIn("colorScheme", source)
        # Light palettes exist both UIs.
        self.assertIn(':root[data-theme="light"]', CSS)
        self.assertIn(':root[data-theme="light"]', CONSOLE)
        # Console script still parses.
        script = CONSOLE.split("<script>", 2)[-1].split("</script>")[0]
        with tempfile.NamedTemporaryFile(
                "w", suffix=".js", delete=False) as fh:
            fh.write(script)
            path = fh.name
        proc = subprocess.run(["node", "--check", path],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_contrast_both_themes(self):
        dark = _vars(CSS.split(':root[data-theme="light"]')[0])
        light_block = CSS.split(':root[data-theme="light"]')[1]
        light = dict(dark)
        light.update(_vars(light_block.split("}")[0]))
        for name, palette in (("dark", dark), ("light", light)):
            for fg in ("text", "muted"):
                for bg in ("bg", "bg-soft", "panel", "panel-2"):
                    ratio = _contrast(palette[fg], palette[bg])
                    self.assertGreaterEqual(
                        ratio, 4.5,
                        f"{name} {fg} on {bg}: {ratio:.2f}")
            self.assertGreaterEqual(
                _contrast(palette["on-accent"],
                          palette["accent-bg"]),
                4.5, f"{name} on-accent")
            self.assertGreaterEqual(
                _contrast(palette["accent"], palette["bg"]),
                4.5, f"{name} accent link")
            self.assertGreaterEqual(
                _contrast(palette["mark-text"], palette["mark"]),
                4.5, f"{name} mark")
        # Console palettes too.
        style = CONSOLE[CONSOLE.index("<style>"):
                        CONSOLE.index("</style>")]
        cdark = _vars(style.split(':root[data-theme="light"]')[0])
        clight = dict(cdark)
        clight.update(_vars(style.split(
            ':root[data-theme="light"]')[1].split("}")[0]))
        for name, palette in (("console dark", cdark),
                              ("console light", clight)):
            for fg in ("text", "muted"):
                for bg in ("bg", "panel", "panel2"):
                    ratio = _contrast(palette[fg], palette[bg])
                    self.assertGreaterEqual(
                        ratio, 4.5,
                        f"{name} {fg} on {bg}: {ratio:.2f}")


if __name__ == "__main__":
    unittest.main()
