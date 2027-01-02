"""Devon web lightbox zoom (audit94).

Before: tapping a thumbnail (cursor: zoom-in) opened
the lightbox, but the image was capped at fit size
(max-width 100%, max-height 78vh) with no way to
enlarge it in either UI -- no click/tap zoom, no
zoom button, no +/- keys. Small text in a
screenshot or document photo stayed unreadable in
the viewer; the only doors were Download or whole
browser zoom.

After: the image sits in a scrollable stage in both
UIs. Clicking/tapping it toggles fit <-> 2x, the
Zoom button in the bar does the same (aria-pressed,
label naming the level), + / - step 1x-2x-3x and 0
resets to fit. Zoomed, the stage scrolls/pans and
the cursor flips to zoom-out. Opening, stepping to
another image, a refresh move and closing all reset
to fit, and Zoom is disabled while the image is
loading or unavailable, so a stale zoom never
carries onto the next image.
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
CSS = (ROOT / "web/vercel/styles.css").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


@unittest.skipUnless(shutil.which("node"), "node required")
class LightboxZoomTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* lightbox:start.*?"
            r"/\* lightbox:end \*/", source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_zoom_logic_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure lightbox block must be identical")
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {lightboxZoomPlan, lightboxZoomWidth," +
    " lightboxZoomLabel};")();
  return {
    toggleIn: f.lightboxZoomPlan(1, "toggle"),
    toggleOut: f.lightboxZoomPlan(2, "toggle"),
    toggleOut3: f.lightboxZoomPlan(3, "toggle"),
    inFromFit: f.lightboxZoomPlan(1, "in"),
    inCap: f.lightboxZoomPlan(3, "in"),
    outStep: f.lightboxZoomPlan(3, "out"),
    outFloor: f.lightboxZoomPlan(1, "out"),
    reset: f.lightboxZoomPlan(3, "reset"),
    junkLevel: f.lightboxZoomPlan("banana", "in"),
    junkAction: f.lightboxZoomPlan(2, "banana"),
    widthFit: f.lightboxZoomWidth(400, 1),
    width2: f.lightboxZoomWidth(400, 2),
    width3: f.lightboxZoomWidth(333.6, 3),
    widthJunk: f.lightboxZoomWidth("banana", 2),
    widthZero: f.lightboxZoomWidth(0, 2),
    labelFit: f.lightboxZoomLabel(1),
    label2: f.lightboxZoomLabel(2),
    label3: f.lightboxZoomLabel(3),
    labelJunk: f.lightboxZoomLabel("banana"),
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        self.assertEqual(r["toggleIn"], 2)
        self.assertEqual(r["toggleOut"], 1)
        self.assertEqual(r["toggleOut3"], 1)
        self.assertEqual(r["inFromFit"], 2)
        self.assertEqual(r["inCap"], 3)
        self.assertEqual(r["outStep"], 2)
        self.assertEqual(r["outFloor"], 1)
        self.assertEqual(r["reset"], 1)
        # Junk never zooms past the first real step and
        # an unknown action keeps the current level.
        self.assertEqual(r["junkLevel"], 2)
        self.assertEqual(r["junkAction"], 2)
        # Fit and junk widths name no pixel width, so
        # the CSS fit caps rule again.
        self.assertEqual(r["widthFit"], "")
        self.assertEqual(r["width2"], "800px")
        self.assertEqual(r["width3"], "1001px")
        self.assertEqual(r["widthJunk"], "")
        self.assertEqual(r["widthZero"], "")
        self.assertEqual(r["labelFit"], "Zoom")
        self.assertEqual(r["label2"], "Zoom 2×")
        self.assertEqual(r["label3"], "Zoom 3×")
        self.assertEqual(r["labelJunk"], "Zoom")

    def test_wiring_both_uis(self):
        # Vercel UI: stage, zoom button, click + keys,
        # reset on show/close, disabled while loading.
        for needle in (
                'stage.id = "chat-lightbox-stage"',
                'btn("chat-lightbox-zoom", "Zoom"',
                '"aria-pressed"',
                'setLightboxZoom("toggle")',
                'setLightboxZoom("in")',
                'setLightboxZoom("out")',
                'setLightboxZoom("reset")',
                "lightboxState.zoom = lightboxZoomPlan(",
                "function paintLightboxZoom()",
                "function setLightboxZoom(action)",
                "resetLightboxZoom();",
                "if (ev.target === stage) closeLightbox();"):
            self.assertTrue(needle in JS, needle)
        for needle in (".chat-lightbox-stage",
                       ".chat-lightbox-img-zoomed",
                       "cursor: zoom-out",
                       "overflow: auto"):
            self.assertTrue(needle in CSS, needle)
        # Console UI: same contract, console ids.
        for needle in (
                'stage.id="lightboxstage"',
                'btn("lightboxzoom","Zoom"',
                '"aria-pressed"',
                'setLightboxZoom("toggle")',
                'setLightboxZoom("in")',
                'setLightboxZoom("out")',
                'setLightboxZoom("reset")',
                "lightboxState.zoom=lightboxZoomPlan(lightboxState.zoom,action);",
                "function paintLightboxZoom()",
                "function setLightboxZoom(action)",
                "resetLightboxZoom();",
                "if(ev.target===stage)closeLightbox();"):
            self.assertTrue(needle in CONSOLE, needle)
        for needle in ("#lightboxstage{",
                       "#lightboximg.zoomed{",
                       "cursor:zoom-out",
                       "overflow:auto"):
            self.assertTrue(needle in CONSOLE, needle)


if __name__ == "__main__":
    unittest.main()
