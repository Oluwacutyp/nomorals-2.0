"""Devon web composer preview: see formatting before sending.

Before: both UIs render Devon's replies richly (bold, lists,
tables, code, checklists), but the composer was blind: a user
typing ``**bold**``, a checklist or a table saw only raw
punctuation and discovered how it rendered only after sending.

After: a Preview toggle beside Send in both UIs shows the
draft rendered by the same rich renderer, labelled not sent,
updating as the draft changes and hiding when the draft is
empty or the toggle is off. Preview never sends, never
mutates the draft, and junk input never shows a panel.
"""
import json
import pathlib
import re
import shutil
import subprocess
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
HTML = (ROOT / "web/vercel/index.html").read_text()
CSS = (ROOT / "web/vercel/styles.css").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


@unittest.skipUnless(shutil.which("node"), "node required")
class PreviewTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* composer-preview:start.*?"
            r"/\* composer-preview:end \*/", source, re.S)
        self.assertIsNotNone(match, "preview pure block missing")
        return match.group(0)

    def test_pure_logic_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure preview block must be identical")
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {previewPlan};")();
  return {
    off: f.previewPlan("**bold**", false),
    on: f.previewPlan("**bold** and - [ ] task", true),
    empty: f.previewPlan("", true),
    blank: f.previewPlan("  \\n \\t ", true),
    junk: [f.previewPlan(null, true),
           f.previewPlan(42, true),
           f.previewPlan("x", "yes"),
           f.previewPlan("x", 1)],
    kept: f.previewPlan("  keep  spaces  ", true),
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1],
                         "both UIs plan identically")
        r = results[0]
        self.assertEqual(r["off"], {"show": False, "text": ""})
        self.assertEqual(r["on"], {
            "show": True, "text": "**bold** and - [ ] task"})
        self.assertEqual(r["empty"], {"show": False, "text": ""})
        self.assertEqual(r["blank"], {"show": False, "text": ""})
        for junk in r["junk"]:
            self.assertEqual(junk, {"show": False, "text": ""})
        self.assertEqual(r["kept"], {
            "show": True, "text": "  keep  spaces  "})

    def test_wiring_both_uis(self):
        # Vercel UI: toggle, panel, refresh + render wiring.
        self.assertIn('id="chat-preview-btn"', HTML)
        self.assertIn('aria-pressed="false"', HTML)
        self.assertIn('id="chat-preview"', HTML)
        self.assertIn("Preview — not sent", HTML)
        self.assertIn("previewPlan(", JS)
        self.assertIn("refreshPreview", JS)
        self.assertIn('renderRichText(body, plan.text)', JS)
        self.assertIn(".chat-preview", CSS)
        # Console UI: same affordance, compact wiring.
        self.assertIn('id="previewbtn"', CONSOLE)
        self.assertIn('id="preview"', CONSOLE)
        self.assertIn("Preview — not sent", CONSOLE)
        self.assertIn("previewPlan(", CONSOLE)
        self.assertIn("refreshPreview", CONSOLE)
        self.assertIn("renderRichText(body,plan.text)", CONSOLE)
        self.assertIn("#preview{", CONSOLE)
        # Preview refresh rides the composer refresh path in
        # both UIs, so send-clear/restore/share-in stay honest.
        self.assertGreaterEqual(JS.count("refreshPreview()"), 2)
        self.assertGreaterEqual(
            CONSOLE.count("refreshPreview()"), 2)


if __name__ == "__main__":
    unittest.main()
