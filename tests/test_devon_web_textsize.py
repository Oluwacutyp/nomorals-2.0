"""Devon web text size.

Before: both UIs rendered at one fixed size — no smaller or
larger text for anyone who needed it, whatever the browser
zoom did to the layout around the transcript.

After: an A-/label/A+ stepped control in both UIs
(Small 90% / Default 100% / Large 115% / Extra large 130%),
persisted per browser under one shared key, applied before
first paint by the boot script so there is no flash of the
wrong size, syncing across tabs. One CSS variable scales the
body text the transcript inherits and the composer/search
fields inherit explicitly; chat chrome sizes are em-based so
they scale with the words they label. The label always names
the current step and percentage, the step buttons disable at
the ends instead of wrapping, and the middle button resets
to Default. A stored value that is not a known step reads as
Default, never as a guessed size.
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


@unittest.skipUnless(shutil.which("node"), "node required")
class TextSizeLogicTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(r"/\* textsize:start.*?/\* textsize:end \*/",
                          source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        self.assertEqual(self._extract(JS), self._extract(CONSOLE),
                         "pure textsize block must be identical")
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {TEXT_SIZES, textSizeChoice, textSizeScale," +
    " textSizeStep, textSizeLabel};")();
  return {
    sizes: f.TEXT_SIZES,
    choices: [f.textSizeChoice("small"), f.textSizeChoice("default"),
      f.textSizeChoice("large"), f.textSizeChoice("xlarge"),
      f.textSizeChoice("huge"), f.textSizeChoice(""),
      f.textSizeChoice(null), f.textSizeChoice(42),
      f.textSizeChoice("LARGE")],
    scales: ["small", "default", "large", "xlarge", "junk"]
      .map((c) => f.textSizeScale(c)),
    up: ["small", "default", "large", "xlarge", "junk"]
      .map((c) => f.textSizeStep(c, 1)),
    down: ["small", "default", "large", "xlarge", "junk"]
      .map((c) => f.textSizeStep(c, -1)),
    labels: ["small", "default", "large", "xlarge", "junk"]
      .map((c) => f.textSizeLabel(c)),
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
        self.assertEqual(first["sizes"],
                         [["small", "Small", 0.9],
                          ["default", "Default", 1],
                          ["large", "Large", 1.15],
                          ["xlarge", "Extra large", 1.3]])
        self.assertEqual(first["choices"],
                         ["small", "default", "large", "xlarge",
                          "default", "default", "default",
                          "default", "default"])
        self.assertEqual(first["scales"], [0.9, 1, 1.15, 1.3, 1])
        # Stepping clamps at both ends; junk steps from Default.
        self.assertEqual(first["up"],
                         ["default", "large", "xlarge", "xlarge",
                          "large"])
        self.assertEqual(first["down"],
                         ["small", "small", "default", "large",
                          "small"])
        self.assertEqual(first["labels"],
                         ["Text: Small (90%)",
                          "Text: Default (100%)",
                          "Text: Large (115%)",
                          "Text: Extra large (130%)",
                          "Text: Default (100%)"])

    def test_wiring_and_no_flash(self):
        # Boot script applies the stored size before CSS in
        # both UIs, under the same shared key the wiring uses.
        self.assertLess(INDEX.index("devon.textsize.v1"),
                        INDEX.index("styles.css"))
        self.assertLess(CONSOLE.index("devon.textsize.v1"),
                        CONSOLE.index("<style>"))
        for source in (INDEX, CONSOLE):
            self.assertIn("dataset.textsize", source)
            self.assertIn('"--text-scale"', source)
            self.assertIn('role="group" aria-label="Text size"',
                          source)
        # Controls + honest default label in both UIs.
        for element_id in ("textsize-down", "textsize-reset",
                           "textsize-up"):
            self.assertIn(f'id="{element_id}"', INDEX)
        for element_id in ("textsizedown", "textsizereset",
                           "textsizeup"):
            self.assertIn(f'id="{element_id}"', CONSOLE)
        for source in (INDEX, CONSOLE):
            self.assertIn("Text: Default (100%)", source)
            self.assertIn('aria-label="Smaller text"', source)
            self.assertIn('aria-label="Larger text"', source)
        # Wiring both UIs: shared key, step/reset, end
        # disabling, cross-tab storage sync.
        for source in (JS, CONSOLE):
            self.assertIn("devon.textsize.v1", source)
            self.assertIn("textSizeStep(choice, -1)", source)
            self.assertIn("textSizeStep(choice, 1)", source)
            self.assertIn('set("default")', source)
            self.assertIn('c === "small"', source)
            self.assertIn('c === "xlarge"', source)
            self.assertIn('"storage"', source)
            self.assertIn("textSizeLabel(c)", source)
        self.assertIn("wireTextSize();", JS)
        # Console script still parses.
        script = CONSOLE.split("<script>", 2)[-1].split("</script>")[0]
        with tempfile.NamedTemporaryFile(
                "w", suffix=".js", delete=False) as fh:
            fh.write(script)
            path = fh.name
        proc = subprocess.run(["node", "--check", path],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_css_scales_transcript_and_composer(self):
        # Web UI: variable defined, body (which the transcript
        # bubbles inherit) scales, composer/search/edit fields
        # inherit explicitly, chat chrome is em-based, and the
        # top bar wraps instead of overflowing at large sizes.
        self.assertIn("--text-scale: 1;", CSS)
        self.assertIn(
            "font: calc(16px * var(--text-scale, 1))/1.55", CSS)
        self.assertIn(".chat-form textarea { flex: 1 1 240px; "
                      "font: inherit; }", CSS)
        self.assertIn(".chat-search-bar input { font: inherit; }",
                      CSS)
        self.assertIn(".chat-who { font-size: 0.75em;", CSS)
        self.assertIn(".chat-meta { font-size: 0.8125em;", CSS)
        self.assertIn(".topbar {\n  display: flex;\n"
                      "  flex-wrap: wrap;", CSS)
        self.assertIn(".textsize .btn:disabled", CSS)
        # Console: variable defined, body scales (transcript
        # rows inherit), composer/search/edit inherit.
        self.assertIn("--text-scale:1;", CONSOLE)
        self.assertIn(
            "font-size:calc(16px*var(--text-scale,1))", CONSOLE)
        self.assertIn("#text,#search,textarea.editbox{font:inherit}",
                      CONSOLE)
        self.assertIn(".textsize button:disabled", CONSOLE)


if __name__ == "__main__":
    unittest.main()
