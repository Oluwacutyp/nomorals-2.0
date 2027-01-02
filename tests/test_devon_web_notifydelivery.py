"""Devon web notification delivery: worker-first, phone-safe.

Before: both UIs delivered the opt-in unread notification
only through ``new Notification(...)``. On Android Chrome
and in an installed iOS web app that constructor throws
("Illegal constructor" -- notifications there must go
through the service worker registration), and the throw
was caught silently, so a person who had explicitly
enabled notifications and granted permission on their
phone was simply never notified; only the badge/title
carried it, exactly where nobody was looking.

After: one identical pure delivery plan in both UIs.
When a service-worker registration is available the
notification is shown through
``registration.showNotification`` (the only door phones
accept, and fine on desktop), with the constructor kept
only as a fallback for browsers with no worker; junk
capability readings deliver nothing rather than guessing.
The notification carries a count-only body, the Devon
icon, renotify under its tag, and a secret-free open
path (bare path + hash, never a query). Both workers
handle ``notificationclick``: close, focus an existing
Devon window and tell it to jump to the new messages, or
open the chat path when no window exists.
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
SW = (ROOT / "web/vercel/media-sw.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE
CONSOLE_SW = web_mod._MEDIA_SW_JS


@unittest.skipUnless(shutil.which("node"), "node required")
class NotifyDeliveryTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* notify-delivery:start.*?"
            r"/\* notify-delivery:end \*/", source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_plan_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure notify-delivery block must "
                         "be identical")
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {notifyDeliveryPlan, notifyOpenPath};")();
  return {
    workerAndCtor: f.notifyDeliveryPlan(true, true),
    workerOnly: f.notifyDeliveryPlan(true, false),
    ctorOnly: f.notifyDeliveryPlan(false, true),
    neither: f.notifyDeliveryPlan(false, false),
    junk: f.notifyDeliveryPlan("yes", 1),
    junkCtor: f.notifyDeliveryPlan(null, "Notification"),
    vercelPath: f.notifyOpenPath("/#/chat"),
    consolePath: f.notifyOpenPath("/console#/chat"),
    queryPath: f.notifyOpenPath("/console?token=x#/chat"),
    protoRelative: f.notifyOpenPath("//evil.example/chat"),
    absolute: f.notifyOpenPath("https://evil.example/"),
    backslash: f.notifyOpenPath("/\\\\evil.example"),
    spaced: f.notifyOpenPath("/con sole"),
    empty: f.notifyOpenPath(""),
    junkPath: f.notifyOpenPath(42),
    longPath: f.notifyOpenPath("/" + "a".repeat(300)),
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
        # Worker first wherever it exists; the constructor
        # (illegal on phones) is only the fallback.
        self.assertEqual(r["workerAndCtor"],
                         {"via": "worker", "fallback": True})
        self.assertEqual(r["workerOnly"],
                         {"via": "worker", "fallback": False})
        self.assertEqual(r["ctorOnly"],
                         {"via": "constructor",
                          "fallback": False})
        self.assertEqual(r["neither"],
                         {"via": "none", "fallback": False})
        # Junk capability readings never guess a door.
        self.assertEqual(r["junk"],
                         {"via": "none", "fallback": False})
        self.assertEqual(r["junkCtor"],
                         {"via": "none", "fallback": False})
        # Open path: bare path + hash only, secret-free.
        self.assertEqual(r["vercelPath"], "/#/chat")
        self.assertEqual(r["consolePath"], "/console#/chat")
        for key in ("queryPath", "protoRelative", "absolute",
                    "backslash", "spaced", "empty",
                    "junkPath", "longPath"):
            self.assertEqual(r[key], "", key)

    def test_wiring_both_uis_and_workers(self):
        for source in (JS, CONSOLE):
            self.assertTrue("notifyDeliveryPlan(" in source)
            self.assertTrue("showNotification" in source)
            self.assertTrue("devon-notification-open" in source)
            self.assertTrue("renotify" in source)
        # Count-only body and each UI's own icon/path.
        self.assertTrue("/icon-192.png" in JS)
        self.assertTrue("/console/icon-192.png" in CONSOLE)
        # Both workers answer the click: close, focus an
        # existing window (telling it to jump), else open.
        for worker in (SW, CONSOLE_SW):
            self.assertTrue("notificationclick" in worker, "notificationclick")
            self.assertTrue("devon-notification-open" in worker, "devon-notification-open")
            self.assertTrue("clients.matchAll" in worker, "clients.matchAll")
            self.assertTrue("clients.openWindow" in worker, "clients.openWindow")
            self.assertTrue("notification.close()" in worker, "notification.close()")
        # Worker scripts still parse.
        for worker in (SW, CONSOLE_SW):
            proc = subprocess.run(
                ["node", "-e",
                 "new Function(require('fs')"
                 ".readFileSync(0, 'utf8'))"],
                input=worker, capture_output=True, text=True,
                timeout=60)
            self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
