"""Devon web back-to-latest: a way home from history.

Before: the jump button only existed for unread replies
(``btn.hidden = count <= 0`` in both UIs) and the scroll
handler only refreshed while already near the bottom.
Scrolling up to re-read already-read history left no
affordance back to the latest message except a long
manual scroll — on a phone, the standard chat gesture
surface had no way home.

After: the same button shows whenever the reader is away
from the bottom — labelled with the unread count when
replies are waiting, "Back to latest" when everything is
read — and hides again at the bottom. The scroll handler
refreshes on every scroll (up reveals, down hides and
marks read), in both UIs.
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
class BackToLatestTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* unread-awareness:start.*?"
            r"/\* unread-awareness:end \*/", source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_plan_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure unread block must be identical")
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {jumpButtonPlan};")();
  return {
    readFar: f.jumpButtonPlan(0, false),
    unreadFar: f.jumpButtonPlan(3, false),
    oneFar: f.jumpButtonPlan(1, false),
    readNear: f.jumpButtonPlan(0, true),
    unreadNear: f.jumpButtonPlan(5, true),
    junkCount: f.jumpButtonPlan("x", false),
    junkNear: f.jumpButtonPlan(0, "yes"),
    nulls: f.jumpButtonPlan(null, null),
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for r in json.loads(proc.stdout):
            self.assertEqual(
                r["readFar"],
                {"show": True, "label": "Back to latest ↓"})
            self.assertEqual(
                r["unreadFar"],
                {"show": True, "label": "3 new messages ↓"})
            self.assertEqual(
                r["oneFar"],
                {"show": True, "label": "1 new message ↓"})
            self.assertEqual(r["readNear"]["show"], False)
            self.assertEqual(r["unreadNear"]["show"], False)
            # Junk count is zero unread, never a fake badge;
            # only a strict true counts as near the bottom.
            self.assertEqual(
                r["junkCount"],
                {"show": True, "label": "Back to latest ↓"})
            self.assertEqual(r["junkNear"]["show"], True)
            self.assertEqual(
                r["nulls"],
                {"show": True, "label": "Back to latest ↓"})

    def test_wiring_both_uis(self):
        # Vercel: plan drives the button; scroll refreshes
        # unconditionally so scrolling up reveals it.
        self.assertIn("jumpButtonPlan(count, unreadNear())", JS)
        self.assertNotIn("btn.hidden = count <= 0", JS)
        self.assertNotIn(
            "if (unreadNear()) refreshUnread(false);", JS)
        # Console twin.
        self.assertIn("jumpButtonPlan(count,unreadNear())",
                      CONSOLE)
        self.assertNotIn("btn.hidden=count<=0", CONSOLE)
        self.assertNotIn(
            "if(unreadNear())refreshUnread(false);", CONSOLE)


if __name__ == "__main__":
    unittest.main()
