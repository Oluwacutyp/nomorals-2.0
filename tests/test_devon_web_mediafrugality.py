"""Devon web data-saver / slow-connection media frugality.

Before: every audio and video player in the transcript was
created with preload="metadata" and every image thumbnail
loaded eagerly, in both UIs, whatever the connection. On a
metered data-saver connection, or a 2g link, merely opening
a chat full of voice notes and videos fetched metadata (and
video poster frames) for all of them before the user asked
to play anything.

After: both UIs read navigator.connection and, when the
user has data saver on or the link reports slow-2g/2g,
players preload nothing and thumbnails load lazily; on a
normal connection behaviour is unchanged. Junk connection
values never degrade the experience.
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
class MediaFrugalityTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* media-frugality:start.*?"
            r"/\* media-frugality:end \*/", source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_frugality_plan_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure frugality block must be identical")
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {mediaFrugalityPlan};")();
  const p = f.mediaFrugalityPlan;
  return {
    normal: p(false, "4g"),
    unknown: p(undefined, undefined),
    dataSaver: p(true, "4g"),
    slow2g: p(false, "slow-2g"),
    twoG: p(false, "2g"),
    threeG: p(false, "3g"),
    junkSaver: p("yes", "4g"),
    junkType: p(false, "dialup"),
    junkCase: p(false, "2G"),
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        frugal = {"preload": "none", "lazyImages": True}
        normal = {"preload": "metadata", "lazyImages": False}
        for r in json.loads(proc.stdout):
            for key in ("dataSaver", "slow2g", "twoG"):
                self.assertEqual(r[key], frugal, key)
            # A normal or unknown connection, and junk
            # values, keep today's behaviour exactly.
            for key in ("normal", "unknown", "threeG",
                        "junkSaver", "junkType", "junkCase"):
                self.assertEqual(r[key], normal, key)

    def test_wiring_both_uis(self):
        for src in (JS, CONSOLE):
            self.assertTrue("devonMediaFrugality" in src)
            self.assertTrue("mediaFrugalityPlan" in src)
            self.assertTrue("navigator.connection" in src)
            self.assertTrue("saveData" in src)
            self.assertTrue("effectiveType" in src)
            # No transcript player hardcodes metadata
            # preload any more; the plan decides.
            self.assertTrue('preload = "metadata"' not in src)
            self.assertTrue('.preload="metadata"' not in src)
            self.assertTrue(
                'preload="metadata"' not in src.replace(
                    'id="recaudio" controls '
                    'preload="metadata"', ""))
            self.assertTrue("lazyImages" in src)
            self.assertTrue('decoding = "async"' in src or 'decoding="async"' in src)


if __name__ == "__main__":
    unittest.main()
