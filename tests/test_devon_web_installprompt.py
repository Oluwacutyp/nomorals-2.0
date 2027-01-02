"""Devon web install prompt (audit106).

Before: audit99 made both UIs installable (manifest,
icons, standalone), but nothing captured
``beforeinstallprompt`` (0 hits in either UI), so the
only way to install Devon was hunting the browser's
own menu — most users never find it, and the browser's
offer was discarded.

After: one identical installprompt block in both UIs
plans an "Install Devon" button shown only when the
browser has really offered installation, never inside
the already-installed app, never after install, and
never twice while a prompt is open. Wiring captures
the offer, prompts on the user's click, names the
outcome, and hides on ``appinstalled``. Browsers that
never offer (iOS Safari) show no dead button.
"""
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
class InstallPromptTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* installprompt:start.*?"
            r"/\* installprompt:end \*/", source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_plan_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure installprompt block identical")
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = [];
for (const block of blocks) {
  const f = new Function(block +
    ";return {installPromptPlan, installOutcomePlan};")();
  out.push({
    offered: f.installPromptPlan({offered: true}),
    notOffered: f.installPromptPlan({}),
    standalone: f.installPromptPlan(
      {offered: true, standalone: true}),
    installed: f.installPromptPlan(
      {offered: true, installed: true}),
    prompting: f.installPromptPlan(
      {offered: true, prompting: true}),
    junk: f.installPromptPlan(null),
    junkFlags: f.installPromptPlan(
      {offered: "yes", standalone: 1}),
    accepted: f.installOutcomePlan("accepted"),
    dismissed: f.installOutcomePlan("dismissed"),
    junkOutcome: f.installOutcomePlan("banana"),
    nullOutcome: f.installOutcomePlan(null),
  });
}
console.log(JSON.stringify(out));
"""
        import json
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        self.assertEqual(r["offered"],
                         {"show": True, "reason": "offered"})
        self.assertEqual(r["notOffered"]["show"], False)
        self.assertEqual(r["standalone"]["show"], False)
        self.assertEqual(r["installed"]["show"], False)
        self.assertEqual(r["prompting"]["show"], False)
        self.assertEqual(r["junk"]["show"], False)
        self.assertEqual(r["junkFlags"]["show"], False)
        self.assertIn("installed", r["accepted"].lower())
        self.assertIn("not installed",
                      r["dismissed"].lower())
        self.assertEqual(r["junkOutcome"], "")
        self.assertEqual(r["nullOutcome"], "")

    def test_wiring_both_uis(self):
        # Button ships hidden in both UIs: no dead button
        # where the browser never offers installation.
        self.assertIn('id="install-btn"', HTML)
        self.assertRegex(
            HTML, r'id="install-btn"[^>]*hidden')
        self.assertIn('id="installbtn"', CONSOLE)
        self.assertRegex(
            CONSOLE, r'id="installbtn"[^>]*hidden')
        for source in (JS, CONSOLE):
            self.assertIn("beforeinstallprompt", source)
            self.assertIn("appinstalled", source)
            # the offer is captured, not discarded
            self.assertRegex(
                source,
                r"beforeinstallprompt[\s\S]{0,400}"
                r"preventDefault\(\)")
            # prompt only from the user's click handler
            self.assertIn(".prompt()", source)
            self.assertIn("userChoice", source)
            # never offered inside the installed app
            self.assertIn("display-mode: standalone",
                          source)


if __name__ == "__main__":
    unittest.main()
