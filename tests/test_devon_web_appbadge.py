"""Devon web installed-app unread badge (audit100).

Before: audit99 made both UIs installable, and unread
replies already painted the tab title and jump button --
but nothing called the Badging API, so the installed
Devon icon on the home screen / dock never showed the
unread count, and a badge set by anything else could
never be cleared by reading.

After: refreshUnread in both UIs paints the app badge
from the same unread count as the title -- setAppBadge
with the exact count while unread, clearAppBadge at
zero (including the first refresh, so a stale badge
from an earlier session dies), only when the count
changed, fully guarded where the API is missing or
refuses (no permission, not installed) so title and
jump button still carry it.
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
class AppBadgeTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* unread-awareness:start.*?"
            r"/\* unread-awareness:end \*/", source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_badge_plan_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure unread block must be identical")
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {unreadBadgePlan};")();
  return {
    three: f.unreadBadgePlan(3, true),
    one: f.unreadBadgePlan(1, true),
    big: f.unreadBadgePlan(250, true),
    zero: f.unreadBadgePlan(0, true),
    junk: f.unreadBadgePlan("3", true),
    neg: f.unreadBadgePlan(-2, true),
    nan: f.unreadBadgePlan(NaN, true),
    unsupported: f.unreadBadgePlan(3, false),
    unsupportedZero: f.unreadBadgePlan(0, false),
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
        self.assertEqual(r["three"],
                         {"action": "set", "count": 3})
        self.assertEqual(r["one"],
                         {"action": "set", "count": 1})
        # Exact count, no fake cap: the OS renders it.
        self.assertEqual(r["big"],
                         {"action": "set", "count": 250})
        self.assertEqual(r["zero"], {"action": "clear"})
        self.assertEqual(r["junk"], {"action": "clear"})
        self.assertEqual(r["neg"], {"action": "clear"})
        self.assertEqual(r["nan"], {"action": "clear"})
        self.assertEqual(r["unsupported"],
                         {"action": "none"})
        self.assertEqual(r["unsupportedZero"],
                         {"action": "none"})

    def test_refresh_paints_badge_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn("navigator.setAppBadge", source)
            self.assertIn("navigator.clearAppBadge", source)
            self.assertIn("unreadBadgePlan(", source)
            # Painted from refreshUnread, the one place the
            # title count is computed, so badge/title/jump
            # can never disagree.
            refresh = source[source.index(
                "function refreshUnread"):]
            refresh = refresh[:refresh.index(
                "function jumpToNew")]
            self.assertIn("paintUnreadBadge(count)", refresh)
            # Guarded: missing API or a refused promise
            # (not installed / no permission) never breaks
            # the refresh.
            paint = source[source.index(
                "function paintUnreadBadge"):]
            paint = paint[:1200]
            self.assertIn("catch", paint)


if __name__ == "__main__":
    unittest.main()
