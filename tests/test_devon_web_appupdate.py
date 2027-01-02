"""Devon web app-update awareness banner.

Before: both UIs were installable with an offline shell
(audit115) and an offline banner (audit116), but a tab or
installed app left open never learned a new Devon had
shipped: nothing called registration.update(), there was
no updatefound handling, and the only controllerchange
listener just re-posted the media token. The page in
memory stayed stale until a manual reload the user had
no reason to do.

After: both UIs remember whether a service worker already
controlled the page at boot; when a new worker takes over
(controllerchange with a prior controller) a banner offers
Reload, naming that the draft and queued messages stay
saved. First install never shows it, junk never shows it,
Later dismisses it, and both UIs re-check for updates on
returning to the tab and hourly.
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
class AppUpdateTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* app-update:start.*?"
            r"/\* app-update:end \*/", source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_update_plan_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure update block must be identical")
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {appUpdatePlan};")();
  return {
    ready: f.appUpdatePlan(true, true, false),
    firstInstall: f.appUpdatePlan(false, true, false),
    notReady: f.appUpdatePlan(true, false, false),
    dismissed: f.appUpdatePlan(true, true, true),
    junkHad: f.appUpdatePlan("yes", true, false),
    junkReady: f.appUpdatePlan(true, "yes", false),
    junkDismissed: f.appUpdatePlan(true, true, "yes"),
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for r in json.loads(proc.stdout):
            self.assertTrue(r["ready"]["show"])
            self.assertIn("new version", r["ready"]["text"])
            self.assertIn("Reload", r["ready"]["text"])
            self.assertIn("stay saved", r["ready"]["text"])
            # First install is not an update.
            self.assertEqual(r["firstInstall"],
                             {"show": False, "text": ""})
            self.assertEqual(r["notReady"],
                             {"show": False, "text": ""})
            self.assertEqual(r["dismissed"],
                             {"show": False, "text": ""})
            # Only strict booleans move the banner; a junk
            # dismissed value must not hide a real update.
            self.assertEqual(r["junkHad"],
                             {"show": False, "text": ""})
            self.assertEqual(r["junkReady"],
                             {"show": False, "text": ""})
            self.assertTrue(r["junkDismissed"]["show"])

    def test_wiring_both_uis(self):
        # Banner with Reload/Later exists in both UIs,
        # hidden at boot.
        self.assertIn('id="app-update-banner"', HTML)
        self.assertIn('id="app-update-reload"', HTML)
        self.assertIn('id="app-update-dismiss"', HTML)
        self.assertIn('id="appupdatebanner"', CONSOLE)
        self.assertIn('id="appupdatereload"', CONSOLE)
        self.assertIn('id="appupdatedismiss"', CONSOLE)
        for src in (JS, CONSOLE):
            # Prior controller captured, takeover listened
            # for, and updates actively re-checked instead
            # of waiting for a navigation.
            self.assertIn("appUpdateHadController", src)
            self.assertIn("refreshAppUpdateBanner", src)
            self.assertIn('"controllerchange"', src)
            self.assertIn(".update()", src)
            self.assertIn("checkForAppUpdate", src)


if __name__ == "__main__":
    unittest.main()
