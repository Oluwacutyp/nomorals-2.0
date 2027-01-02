"""Devon web offline awareness banner.

Before: the installed app opened offline (audit115) and sends
queued offline, but nothing told the user they were offline:
the Vercel connection bar kept saying "Connected" from the
last successful probe and the console said nothing at all
until a send failed. There was no "offline" listener and no
navigator.onLine read in either UI.

After: both UIs show an offline banner the moment the
browser reports offline (and on boot when already offline),
naming that drafts stay saved and sends queue and go
automatically on reconnect, with the queued count when any
are waiting. The banner hides on reconnect; junk online
values never show it.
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
CONSOLE = web_mod._CONSOLE_PAGE


@unittest.skipUnless(shutil.which("node"), "node required")
class OfflineBannerTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* offline-banner:start.*?"
            r"/\* offline-banner:end \*/", source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_banner_plan_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure banner block must be identical")
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {offlineBannerPlan};")();
  return {
    online: f.offlineBannerPlan(true, 3),
    offline: f.offlineBannerPlan(false, 0),
    one: f.offlineBannerPlan(false, 1),
    many: f.offlineBannerPlan(false, 4),
    junkOnline: f.offlineBannerPlan("no", 2),
    junkCount: f.offlineBannerPlan(false, "x"),
    negCount: f.offlineBannerPlan(false, -2),
    fracCount: f.offlineBannerPlan(false, 2.9),
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for r in json.loads(proc.stdout):
            self.assertEqual(r["online"],
                             {"show": False, "text": ""})
            self.assertTrue(r["offline"]["show"])
            self.assertIn("offline", r["offline"]["text"])
            self.assertIn("queue", r["offline"]["text"])
            self.assertNotIn("queued)", r["offline"]["text"])
            self.assertIn("(1 message queued)",
                          r["one"]["text"])
            self.assertIn("(4 messages queued)",
                          r["many"]["text"])
            # Only a strict false from the browser shows
            # the banner; junk never cries offline.
            self.assertEqual(r["junkOnline"],
                             {"show": False, "text": ""})
            self.assertNotIn("queued)", r["junkCount"]["text"])
            self.assertNotIn("queued)", r["negCount"]["text"])
            self.assertIn("(2 messages queued)",
                          r["fracCount"]["text"])

    def test_wiring_both_uis(self):
        # Banner element exists in both UIs, hidden at boot.
        self.assertIn('id="offline-banner"', HTML)
        self.assertIn('id="offlinebanner"', CONSOLE)
        # Both UIs listen for offline, re-check on online,
        # and read the boot state.
        for src in (JS, CONSOLE):
            self.assertIn('"offline"', src)
            self.assertIn("navigator.onLine", src)
            self.assertIn("refreshOfflineBanner", src)
        # Vercel: the stale "Connected" bar is corrected
        # while offline instead of claiming a live link.
        self.assertIn("Offline — Devon unreachable", JS)


if __name__ == "__main__":
    unittest.main()
