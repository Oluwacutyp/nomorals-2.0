"""Devon web lightbox refresh honesty (audit18).

Before: refreshLightboxCaption rebuilt the image list on sync
but bailed (`if (idx < 0) return`) when the image being viewed
was no longer in the transcript. Deleting that photo, clearing
everywhere, or trimming it past the retained window on another
device left it on screen in the open lightbox indefinitely -
caption words, cached blob bytes and a working Download -
while prev/next stepped through the stale list, including
other deleted images served from the cached-url map. Server
bytes were already dropped (audit10); the open viewer undid it.

After: a pure lightboxRefreshPlan (identical in both UIs)
keeps the current image when it survives, moves to the nearest
remaining image (naming why) when it is gone, and closes the
viewer when none remain. Cached blob URLs for images no longer
in the transcript are revoked and dropped on every refresh and
on open, so a deleted image cannot be stepped back to or
downloaded from cache.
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
class LightboxRefreshTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* lightbox:start.*?"
            r"/\* lightbox:end \*/", source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_refresh_plan_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure lightbox block must be identical")
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {lightboxRefreshPlan};")();
  const img = function (id) { return {id: id}; };
  return {
    keep: f.lightboxRefreshPlan(
      "b", 1, [img("a"), img("b"), img("c")],
      ["a", "b", "gone"]),
    keepShifted: f.lightboxRefreshPlan(
      "c", 2, [img("c")], ["a", "c"]),
    moveMid: f.lightboxRefreshPlan(
      "b", 1, [img("a"), img("c")], ["a", "b", "c"]),
    moveEnd: f.lightboxRefreshPlan(
      "c", 2, [img("a"), img("b")], ["c"]),
    moveStart: f.lightboxRefreshPlan(
      "a", 0, [img("b"), img("c")], []),
    close: f.lightboxRefreshPlan(
      "a", 0, [], ["a", "b"]),
    junk: f.lightboxRefreshPlan(
      null, -3, null, null),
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
        # Surviving current image: keep, prune only the gone id.
        self.assertEqual(r["keep"], {
            "action": "keep", "index": 1, "prune": ["gone"]})
        self.assertEqual(r["keepShifted"], {
            "action": "keep", "index": 0, "prune": ["a"]})
        # Deleted current image: nearest remaining, cache pruned
        # so it cannot be stepped back to or downloaded.
        self.assertEqual(r["moveMid"], {
            "action": "move", "index": 1, "prune": ["b"]})
        self.assertEqual(r["moveEnd"], {
            "action": "move", "index": 1, "prune": ["c"]})
        self.assertEqual(r["moveStart"], {
            "action": "move", "index": 0, "prune": []})
        # Nothing remains (clear-everywhere): close, prune all.
        self.assertEqual(r["close"], {
            "action": "close", "index": -1,
            "prune": ["a", "b"]})
        self.assertEqual(r["junk"], {
            "action": "close", "index": -1, "prune": []})

    def test_wiring_both_uis(self):
        for source, name in ((JS, "web"), (CONSOLE, "console")):
            self.assertTrue("lightboxRefreshPlan(" in source, name)
            self.assertTrue("revokeObjectURL" in source, name)
            # The stale-list bail is gone from both refresh paths.
            self.assertFalse("if(idx<0)return;" in source, name)
            self.assertFalse("if (idx < 0) return;" in source, name)
            # The move is named, never a silent swap.
            self.assertTrue(
                "no longer in the transcript" in source, name)


if __name__ == "__main__":
    unittest.main()
