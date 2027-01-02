"""Devon web reading-position restore.

Before: scrolling up to re-read history, then reloading (or
the installed app being evicted and reopened), always landed
back at the latest message — the reading place was lost and
finding it again meant scrolling the whole history. Nothing
persisted a scroll anchor in either UI.

After: while the reader is away from the bottom, the topmost
visible entry id + its offset are kept in this browser only
(no words ride the anchor); on the first render after reload
the log/window returns to that entry, Back to latest still
shows, and scrolling to the bottom clears the anchor so a
reader who finished history reopens at the latest. A deep
link still wins over the anchor.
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
CONSOLE = web_mod._CONSOLE_PAGE


@unittest.skipUnless(shutil.which("node"), "node required")
class ScrollAnchorTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* scroll-anchor:start.*?"
            r"/\* scroll-anchor:end \*/", source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_anchor_plan_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure anchor block must be identical")
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {scrollAnchorPlan, scrollAnchorRestore," +
    "cleanScrollAnchor};")();
  const rows = [
    {id: "a1", top: 0, height: 100},
    {id: "b2", top: 110, height: 100},
    {id: "c3", top: 220, height: 100},
    {id: "d4", top: 330, height: 100}];
  return {
    mid: f.scrollAnchorPlan(rows, 150, false),
    top: f.scrollAnchorPlan(rows, 0, false),
    gap: f.scrollAnchorPlan(rows, 215, false),
    bottom: f.scrollAnchorPlan(rows, 300, true),
    past: f.scrollAnchorPlan(rows, 9999, false),
    junkRows: f.scrollAnchorPlan(null, 10, false),
    junkTop: f.scrollAnchorPlan(rows, "x", false),
    restore: f.scrollAnchorRestore(
      {id: "b2", offset: -40}, rows),
    restoreTop: f.scrollAnchorRestore(
      {id: "a1", offset: 0}, rows),
    restoreGone: f.scrollAnchorRestore(
      {id: "zz", offset: 0}, rows),
    restoreJunk: f.scrollAnchorRestore(
      {id: "b2", offset: "x"}, rows),
    clean: f.cleanScrollAnchor(
      JSON.stringify({id: "b2", offset: -40.6})),
    cleanJunk: f.cleanScrollAnchor("{nope"),
    cleanWords: f.cleanScrollAnchor(JSON.stringify(
      {id: "b2 words here", offset: 0})),
    cleanHuge: f.cleanScrollAnchor(JSON.stringify(
      {id: "b2", offset: -99999})),
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for r in json.loads(proc.stdout):
            # Topmost partly-visible entry, offset of its
            # top from the viewport top (negative: scrolled
            # 40px into it).
            self.assertEqual(r["mid"],
                             {"id": "b2", "offset": -40})
            self.assertEqual(r["top"],
                             {"id": "a1", "offset": 0})
            # In the gap between rows the next row anchors.
            self.assertEqual(r["gap"],
                             {"id": "c3", "offset": 5})
            # At the bottom nothing is kept: reopening
            # lands on the latest, as before.
            self.assertIsNone(r["bottom"])
            self.assertIsNone(r["past"])
            self.assertIsNone(r["junkRows"])
            self.assertIsNone(r["junkTop"])
            self.assertEqual(r["restore"], 150)
            self.assertEqual(r["restoreTop"], 0)
            # A cleared/deleted anchor entry restores
            # nothing rather than guessing a place.
            self.assertIsNone(r["restoreGone"])
            self.assertIsNone(r["restoreJunk"])
            self.assertEqual(r["clean"],
                             {"id": "b2", "offset": -41})
            self.assertIsNone(r["cleanJunk"])
            # Only an id and an offset ride the anchor —
            # never message words.
            self.assertIsNone(r["cleanWords"])
            self.assertIsNone(r["cleanHuge"])

    def test_wiring_both_uis(self):
        # Vercel: log scroll saves, first render restores,
        # deep-link paint still runs after the restore.
        self.assertIn("devon.web.chat.scrollanchor", JS)
        self.assertIn("function saveScrollAnchor()", JS)
        self.assertIn("function restoreScrollAnchor()", JS)
        self.assertIn("restoreScrollAnchor();", JS)
        # Console twin on the window scroll.
        self.assertIn("devon.console.chat.scrollanchor",
                      CONSOLE)
        self.assertIn("function saveScrollAnchor()", CONSOLE)
        self.assertIn("function restoreScrollAnchor()",
                      CONSOLE)
        self.assertIn("restoreScrollAnchor();", CONSOLE)


if __name__ == "__main__":
    unittest.main()
